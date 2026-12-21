"""pgvector 儲存測試：設定驗證、連線、schema 檢查（第 2 階段）與建庫寫入（第 3 階段）。

整合測試需要資料庫：設定環境變數 TEST_DATABASE_URL 才會執行，否則 skip。
寫入類測試會清空資料表，所以只允許名稱以 _test 結尾的資料庫。例如（PowerShell）：
    $env:TEST_DATABASE_URL = "postgresql://rag:rag_local_only@127.0.0.1:5433/rag_test"
"""

from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path

import numpy as np
import psycopg
import pytest

from src.rag.config import Settings, load_settings
from src.rag.document_loader import process_uploaded_documents
from src.rag.knowledge_state import commit_knowledge_base
from src.rag.pg_store import (
    EXPECTED_SCHEMA_VERSION,
    PgConnectionError,
    PgSchemaError,
    PgStoreError,
    check_schema,
    config_fingerprint,
    connect,
    describe_database,
    file_rows,
    save_knowledge_base,
    source_type_for,
)
from src.rag.vector_store import create_vector_store_from_vectors, embed_chunks

DB_ENV_KEYS = (
    "VECTOR_STORE_BACKEND",
    "DATABASE_URL",
    "DATABASE_CONNECT_TIMEOUT_SECONDS",
    "EMBEDDING_DIMENSION",
)
TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")
requires_database = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="未設定 TEST_DATABASE_URL，略過 PostgreSQL 整合測試"
)


@pytest.fixture
def clean_db_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in DB_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


# --- 設定 -------------------------------------------------------------------


def test_default_backend_is_faiss_without_database() -> None:
    settings = Settings()

    assert settings.vector_store_backend == "faiss"
    assert settings.database_url == ""
    assert settings.embedding_dimension == 1024


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"vector_store_backend": "chroma"}, "VECTOR_STORE_BACKEND"),
        ({"vector_store_backend": "pgvector"}, "DATABASE_URL 不可為空白"),
        ({"vector_store_backend": "pgvector", "database_url": "mysql://x"}, "postgresql://"),
        ({"database_connect_timeout_seconds": 0}, "DATABASE_CONNECT_TIMEOUT_SECONDS"),
        ({"embedding_dimension": 0}, "EMBEDDING_DIMENSION"),
    ],
)
def test_settings_reject_invalid_database_values(kwargs: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        Settings(**kwargs)


def test_load_settings_reads_database_values(tmp_path, monkeypatch, clean_db_env) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text(
        "VECTOR_STORE_BACKEND= PgVector \n"
        "DATABASE_URL=postgresql://rag:secret@127.0.0.1:5433/rag\n"
        "DATABASE_CONNECT_TIMEOUT_SECONDS=3\n",
        encoding="utf-8",
    )

    settings = load_settings(env_path=env_path, override_env=True)

    assert settings.vector_store_backend == "pgvector"
    assert settings.database_url == "postgresql://rag:secret@127.0.0.1:5433/rag"
    assert settings.database_connect_timeout_seconds == 3
    assert settings.embedding_dimension == 1024


def test_settings_repr_hides_database_password() -> None:
    settings = Settings(
        vector_store_backend="pgvector",
        database_url="postgresql://rag:top-secret@127.0.0.1:5433/rag",
    )

    assert "top-secret" not in repr(settings)


def test_describe_database_omits_credentials() -> None:
    described = describe_database("postgresql://rag:top-secret@127.0.0.1:5433/rag")

    assert described == "127.0.0.1:5433/rag"


# --- 連線（不需資料庫） --------------------------------------------------------


def test_connection_failure_message_hides_password() -> None:
    # 連到本機沒有服務的埠號，預期很快失敗。
    settings = Settings(
        vector_store_backend="pgvector",
        database_url="postgresql://rag:top-secret@127.0.0.1:1/rag",
        database_connect_timeout_seconds=2,
    )

    with pytest.raises(PgConnectionError) as error:
        with connect(settings):
            pass

    assert "top-secret" not in str(error.value)
    assert "127.0.0.1:1/rag" in str(error.value)
    assert error.value.__cause__ is None


# --- 整合測試（需資料庫） ------------------------------------------------------


@requires_database
def test_connect_and_check_schema() -> None:
    settings = Settings(vector_store_backend="pgvector", database_url=TEST_DATABASE_URL)

    with connect(settings) as conn:
        info = check_schema(conn, settings)

    assert info.version == EXPECTED_SCHEMA_VERSION
    assert info.embedding_dim == 1024


@requires_database
def test_check_schema_rejects_dimension_mismatch() -> None:
    settings = Settings(
        vector_store_backend="pgvector",
        database_url=TEST_DATABASE_URL,
        embedding_dimension=768,
    )

    with connect(settings) as conn, pytest.raises(PgSchemaError, match="768"):
        check_schema(conn, settings)


# --- 第 3 階段：建庫寫入 ------------------------------------------------------

EXCEL_FIXTURES = Path(__file__).parent / "fixtures" / "excel"


class FakeEmbeddings:
    """固定向量的假 Embedding：不需要 Ollama。"""

    def __init__(self, dimension: int = 1024, *, count_offset: int = 0, poison: bool = False) -> None:
        self.dimension = dimension
        self.count_offset = count_offset
        self.poison = poison

    def _vector(self, text: str) -> list[float]:
        seed = int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:8], 16)
        vector = np.random.default_rng(seed).standard_normal(self.dimension)
        vector /= np.linalg.norm(vector)
        if self.poison:
            vector[0] = np.nan
        return vector.tolist()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors = [self._vector(text) for text in texts]
        return vectors[: len(vectors) - self.count_offset] if self.count_offset else vectors

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


def _upload(path: Path) -> io.BytesIO:
    upload = io.BytesIO(path.read_bytes())
    upload.name = path.name
    return upload


def build_sample(names: tuple[str, ...] = ("excel_success_cases.xlsx", "formula_cached_synthetic.xlsx")):
    """用 repo 內的 Excel fixture 建一批真實的 Chunk（不需 OCR／模型）。"""

    uploads = [_upload(EXCEL_FIXTURES / name) for name in names]
    settings = Settings()
    batch = process_uploaded_documents(uploads, settings)
    hashes = {u.name: hashlib.sha256(u.getvalue()).hexdigest() for u in uploads}
    vectors = embed_chunks(batch.chunks, settings, FakeEmbeddings())
    return batch, list(names), hashes, vectors


def test_config_fingerprint_tracks_chunk_settings_only() -> None:
    base = config_fingerprint(Settings())

    assert base == config_fingerprint(Settings())
    assert base != config_fingerprint(Settings(chunk_size=400))
    assert base == config_fingerprint(Settings(top_k=5))  # 不影響 Chunk 的設定不列入


@pytest.mark.parametrize(
    ("filename", "expected"),
    [("a.xlsx", "excel"), ("b.PNG", "image"), ("c.jpeg", "image"), ("d.pdf", "pdf")],
)
def test_source_type_for(filename: str, expected: str) -> None:
    assert source_type_for(filename) == expected


@pytest.mark.parametrize(
    ("embeddings", "message"),
    [
        (FakeEmbeddings(count_offset=1), "數量"),
        (FakeEmbeddings(dimension=768), "維度"),
        (FakeEmbeddings(poison=True), "非數值"),
    ],
)
def test_embed_chunks_validates_vectors(embeddings: FakeEmbeddings, message: str) -> None:
    batch, *_ = build_sample(("formula_cached_synthetic.xlsx",))

    with pytest.raises(ValueError, match=message):
        embed_chunks(batch.chunks, Settings(), embeddings)


def test_file_rows_match_chunk_sources() -> None:
    batch, names, hashes, _ = build_sample()

    rows = file_rows(names, hashes, batch)

    assert [row[1] for row in rows] == names
    assert {row[2] for row in rows} == {c.metadata["source_id"] for c in batch.chunks}


def test_file_rows_reject_hash_mismatch() -> None:
    batch, names, hashes, _ = build_sample()
    hashes[names[0]] = "0" * 64

    with pytest.raises(PgStoreError, match="不一致"):
        file_rows(names, hashes, batch)


def test_save_rejects_nul_before_connecting() -> None:
    batch, names, hashes, vectors = build_sample(("formula_cached_synthetic.xlsx",))
    batch.chunks[0].page_content += "\x00"
    unreachable = Settings(
        vector_store_backend="pgvector",
        database_url="postgresql://rag:x@127.0.0.1:1/rag_test",
        database_connect_timeout_seconds=1,
    )

    with pytest.raises(PgStoreError, match="NUL"):
        save_knowledge_base(unreachable, batch, names, hashes, vectors, {})


def test_before_commit_failure_keeps_old_session_state() -> None:
    batch, names, _, vectors = build_sample()
    settings = Settings()
    store = create_vector_store_from_vectors(batch.chunks, vectors, settings, FakeEmbeddings())
    state = {"vector_store": "舊知識庫", "active_knowledge_files": ["old.pdf"]}
    received = {}

    def failing_save(stats):
        received.update(stats)
        raise PgStoreError("模擬資料庫失敗")

    with pytest.raises(PgStoreError):
        commit_knowledge_base(state, batch, store, names, settings, before_commit=failing_save)

    assert state == {"vector_store": "舊知識庫", "active_knowledge_files": ["old.pdf"]}
    assert received["chunks"] == len(batch.chunks)


def test_before_commit_success_then_replaces_state() -> None:
    batch, names, _, vectors = build_sample()
    settings = Settings()
    store = create_vector_store_from_vectors(batch.chunks, vectors, settings, FakeEmbeddings())
    state: dict = {}
    calls = []

    commit_knowledge_base(state, batch, store, names, settings, before_commit=calls.append)

    assert len(calls) == 1
    assert state["vector_store"] is store
    assert state["active_knowledge_files"] == names


# --- 第 3 階段整合測試（需資料庫，且只允許 *_test 資料庫） ---------------------------


@pytest.fixture
def test_db_settings() -> Settings:
    if not TEST_DATABASE_URL:
        pytest.skip("未設定 TEST_DATABASE_URL，略過 PostgreSQL 整合測試")
    target = describe_database(TEST_DATABASE_URL)
    if not target.endswith("_test"):
        pytest.fail(f"寫入測試只能使用名稱以 _test 結尾的資料庫，目前為 {target}")
    settings = Settings(vector_store_backend="pgvector", database_url=TEST_DATABASE_URL)
    with connect(settings) as conn:
        conn.execute("TRUNCATE knowledge_bases CASCADE")
    return settings


def _db_counts(settings: Settings) -> dict[str, object]:
    with connect(settings) as conn:
        kbs = conn.execute("SELECT id, status FROM knowledge_bases ORDER BY created_at").fetchall()
        return {
            "kbs": kbs,
            "files": conn.execute("SELECT count(*) FROM kb_files").fetchone()[0],
            "chunks": conn.execute("SELECT count(*) FROM chunks").fetchone()[0],
            "texts": conn.execute("SELECT count(*) FROM kb_source_texts").fetchone()[0],
        }


def test_save_writes_complete_knowledge_base(test_db_settings: Settings) -> None:
    batch, names, hashes, vectors = build_sample()
    stats = {"chunks": len(batch.chunks), "average_ocr_confidence": None}

    kb_id = save_knowledge_base(test_db_settings, batch, names, hashes, vectors, stats)

    counts = _db_counts(test_db_settings)
    assert counts["kbs"] == [(kb_id, "active")]
    assert counts["files"] == 2
    assert counts["chunks"] == len(batch.chunks)
    assert counts["texts"] == len(batch.parsed_text_by_source)
    with connect(test_db_settings) as conn:
        kb = conn.execute(
            "SELECT embedding_model, embedding_dim, config_fingerprint, stats FROM knowledge_bases"
        ).fetchone()
        rows = conn.execute(
            "SELECT chunk_id, page_content, metadata, embedding FROM chunks ORDER BY position"
        ).fetchall()
    assert kb == ("bge-m3", 1024, config_fingerprint(test_db_settings), stats)
    for chunk, vector, (chunk_id, content, metadata, embedding) in zip(batch.chunks, vectors, rows, strict=True):
        assert chunk_id == chunk.metadata["chunk_id"]
        assert content == chunk.page_content
        assert metadata == json.loads(json.dumps(chunk.metadata, ensure_ascii=False))
        np.testing.assert_allclose(embedding, vector, rtol=0, atol=0)


def test_second_save_replaces_previous_knowledge_base(test_db_settings: Settings) -> None:
    first = save_knowledge_base(test_db_settings, *build_sample(), {})
    batch, names, hashes, vectors = build_sample(("formula_cached_synthetic.xlsx",))

    second = save_knowledge_base(test_db_settings, batch, names, hashes, vectors, {})

    counts = _db_counts(test_db_settings)
    assert first != second
    assert counts["kbs"] == [(second, "active")]
    assert counts["files"] == 1
    assert counts["chunks"] == len(batch.chunks)


def test_failed_save_rolls_back_and_keeps_old_knowledge_base(test_db_settings: Settings) -> None:
    first = save_knowledge_base(test_db_settings, *build_sample(), {})
    before = _db_counts(test_db_settings)
    batch, names, hashes, vectors = build_sample(("formula_cached_synthetic.xlsx",))
    vectors = vectors.copy()
    vectors[-1, 0] = np.nan  # pgvector 拒絕 NaN：寫入 Chunk 途中由資料庫報錯

    with pytest.raises(psycopg.Error):
        save_knowledge_base(test_db_settings, batch, names, hashes, vectors, {})

    assert _db_counts(test_db_settings) == before
    assert before["kbs"] == [(first, "active")]
