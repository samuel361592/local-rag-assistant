"""PostgreSQL + pgvector 知識庫儲存。

對應 docs/pgvector-storage-spec-v0.1.md。目前完成：
- 第 2 階段：連線與 schema 檢查
- 第 3 階段：建庫寫入（單一交易，失敗完整回滾）
- 第 4 階段：PgVectorStore 向量搜尋
- 第 5 階段：重開後載入生效中的知識庫
- 第 6 階段：清空知識庫
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from hashlib import sha256
from pathlib import Path
from typing import Any

import numpy as np
import psycopg
import rfc8785
from pgvector.psycopg import register_vector
from psycopg.conninfo import conninfo_to_dict
from psycopg.types.json import Jsonb

from langchain_core.documents import Document

from .chunk_identity import digest
from .config import Settings
from .document_loader import DocumentBatch
from .ocr_service import SUPPORTED_IMAGE_SUFFIXES
from .retrieval_errors import DenseRetrievalError

EXPECTED_SCHEMA_VERSION = 1


class PgStoreError(RuntimeError):
    """資料庫儲存相關錯誤；訊息不得包含密碼。"""


class PgConnectionError(PgStoreError):
    """無法連線到 PostgreSQL。"""


class PgSchemaError(PgStoreError):
    """資料庫 schema 不存在、版本不符或向量維度不符。"""


class KnowledgeBaseMismatchError(PgStoreError):
    """資料庫中的知識庫以不同 Embedding 模型或維度建立，無法與目前設定一起使用。"""


@dataclass(frozen=True, slots=True)
class SchemaInfo:
    version: int
    embedding_dim: int


def describe_database(database_url: str) -> str:
    """回傳不含帳號密碼的連線描述，例如 127.0.0.1:5433/rag。"""

    try:
        parts = conninfo_to_dict(database_url)
    except psycopg.ProgrammingError:
        return "（無法解析的 DATABASE_URL）"
    host = parts.get("host") or "localhost"
    port = parts.get("port") or "5432"
    dbname = parts.get("dbname") or "?"
    return f"{host}:{port}/{dbname}"


@contextmanager
def connect(settings: Settings) -> Iterator[psycopg.Connection]:
    """開啟一條連線並註冊 pgvector 型別；離開 with 區塊時自動關閉。

    離開時若沒有例外會 COMMIT，有例外則 ROLLBACK（psycopg 的預設行為）。
    """

    target = describe_database(settings.database_url)
    try:
        conn = psycopg.connect(
            settings.database_url,
            connect_timeout=settings.database_connect_timeout_seconds,
        )
    except psycopg.OperationalError:
        # 不附上原始例外（from None）：其訊息可能帶有帳號資訊。
        raise PgConnectionError(
            f"無法連線到 PostgreSQL（{target}）。請確認 Docker Desktop 已啟動，"
            "並在專案資料夾執行 docker compose up -d。"
        ) from None
    with conn:
        try:
            register_vector(conn)
        except psycopg.ProgrammingError as exc:
            raise PgSchemaError(
                f"資料庫（{target}）尚未啟用 pgvector 擴充；請確認使用專案的 docker-compose.yml 建立資料庫。"
            ) from exc
        yield conn


def check_schema(conn: psycopg.Connection, settings: Settings) -> SchemaInfo:
    """確認 schema 版本與 chunks.embedding 向量維度符合程式預期。"""

    try:
        row = conn.execute("SELECT max(version) FROM schema_version").fetchone()
    except psycopg.errors.UndefinedTable as exc:
        raise PgSchemaError(
            "找不到 schema_version 資料表；資料庫可能尚未初始化。"
            "可執行 docker compose down -v 後再 docker compose up -d 重新建立。"
        ) from exc
    version = row[0] if row else None
    if version != EXPECTED_SCHEMA_VERSION:
        raise PgSchemaError(
            f"資料庫 schema 版本為 {version}，程式需要 {EXPECTED_SCHEMA_VERSION}。"
        )

    # pgvector 把 vector(N) 的 N 存在 atttypmod。
    row = conn.execute(
        """
        SELECT atttypmod FROM pg_attribute
        WHERE attrelid = 'chunks'::regclass AND attname = 'embedding' AND NOT attisdropped
        """
    ).fetchone()
    if row is None:
        raise PgSchemaError("chunks 資料表缺少 embedding 欄位。")
    embedding_dim = row[0]
    if embedding_dim != settings.embedding_dimension:
        raise PgSchemaError(
            f"資料庫向量維度為 {embedding_dim}，但 EMBEDDING_DIMENSION={settings.embedding_dimension}；"
            "兩者必須相同。"
        )
    return SchemaInfo(version=version, embedding_dim=embedding_dim)


# --- 第 3 階段：建庫寫入 ------------------------------------------------------

FINGERPRINT_FIELDS = (
    "embedding_model", "chunk_size", "chunk_overlap", "ocr_mode", "ocr_min_text_chars",
    "vlm_enabled", "vlm_mode", "vlm_model",
    "excel_max_file_size_mb", "excel_max_sheets", "excel_max_row_index",
    "excel_max_column_index", "excel_max_cell_chars", "excel_max_row_chars",
    "excel_max_chunk_chars",
)
SOURCE_TEXT_KINDS = {
    "parsed": "parsed_text_by_source",
    "ocr": "ocr_text_by_source",
    "visual": "visual_text_by_source",
    "vlm_failure": "vlm_failures_by_source",
}
# metadata 理論上都是 JSON 型別；遇到例外型別時轉成文字，而不是讓整批建庫失敗。
_jsonb = partial(Jsonb, dumps=partial(json.dumps, ensure_ascii=False, default=str))


def config_fingerprint(settings: Settings) -> str:
    """影響 Chunk 內容的設定指紋（規格 6.3）。設定相同時永遠得到相同結果。"""

    values = {name: getattr(settings, name) for name in FINGERPRINT_FIELDS}
    return sha256(rfc8785.dumps(values)).hexdigest()


def source_type_for(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix == ".xlsx":
        return "excel"
    if suffix in SUPPORTED_IMAGE_SUFFIXES:
        return "image"
    return "pdf"


def file_rows(
    filenames: Sequence[str], source_hashes: Mapping[str, str], batch: DocumentBatch,
) -> list[tuple[int, str, str, str]]:
    """組出 kb_files 的資料列，並與 Chunk 上的來源資訊交叉核對。"""

    rows = []
    for position, filename in enumerate(filenames):
        content_sha = source_hashes[filename]
        source_id = digest("source-v1\0" + source_type_for(filename) + "\0" + content_sha)
        rows.append((position, filename, source_id, content_sha))
    known = {(name, sid) for _, name, sid, _ in rows}
    for chunk in batch.chunks:
        m = chunk.metadata
        if (m["source_filename"], m["source_id"]) not in known:
            raise PgStoreError(f"Chunk 的來源「{m['source_filename']}」與上傳檔案清單不一致。")
    return rows


def _reject_nul(text: str, where: str) -> None:
    # PostgreSQL 的 text／jsonb 不能存 NUL 字元；不默默刪除，以免內容與雜湊不一致。
    if "\x00" in text:
        raise PgStoreError(f"{where} 含有 NUL 字元，PostgreSQL 無法儲存；請檢查來源檔案。")


def save_knowledge_base(
    settings: Settings,
    batch: DocumentBatch,
    filenames: Sequence[str],
    source_hashes: Mapping[str, str],
    vectors: np.ndarray,
    stats: Mapping[str, Any],
    kb_id: uuid.UUID | None = None,
) -> uuid.UUID:
    """以單一交易寫入新知識庫並設為 active，刪除舊知識庫（規格 7.1）。

    任一步驟失敗都會 ROLLBACK：資料庫維持舊的 active 知識庫，不留下半成品。
    kb_id 可預先指定，讓 PgVectorStore 在寫入前就知道要查哪個知識庫。
    """

    chunks = batch.chunks
    if len(vectors) != len(chunks):
        raise PgStoreError(f"向量數量 {len(vectors)} 與 Chunk 數量 {len(chunks)} 不符。")
    files = file_rows(filenames, source_hashes, batch)
    for chunk in chunks:
        _reject_nul(chunk.page_content, f"「{chunk.metadata['source_filename']}」的 Chunk")
    texts = []
    for kind, attribute in SOURCE_TEXT_KINDS.items():
        for source_key, content in getattr(batch, attribute).items():
            _reject_nul(content, f"「{source_key}」的預覽文字")
            texts.append((kind, source_key, content))

    kb_id = kb_id or uuid.uuid4()
    with connect(settings) as conn:
        check_schema(conn, settings)
        with conn.transaction():
            # 先以 retired 寫入，最後才切換為 active，避免違反「只有一個 active」索引。
            conn.execute(
                """
                INSERT INTO knowledge_bases
                    (id, status, embedding_model, embedding_dim, config_fingerprint, stats)
                VALUES (%s, 'retired', %s, %s, %s, %s)
                """,
                (kb_id, settings.embedding_model, settings.embedding_dimension,
                 config_fingerprint(settings), _jsonb(dict(stats))),
            )
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO kb_files (kb_id, position, filename, source_id, source_content_sha256)"
                    " VALUES (%s, %s, %s, %s, %s)",
                    [(kb_id, *row) for row in files],
                )
                cur.executemany(
                    """
                    INSERT INTO chunks (kb_id, chunk_id, position, source_id, source_type,
                                        content_type, page_content, metadata, embedding)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    [
                        (kb_id, c.metadata["chunk_id"], position, c.metadata["source_id"],
                         c.metadata["source_type"], c.metadata["content_type"],
                         c.page_content, _jsonb(c.metadata), vector)
                        for position, (c, vector) in enumerate(zip(chunks, vectors, strict=True))
                    ],
                )
                cur.executemany(
                    "INSERT INTO kb_source_texts (kb_id, kind, source_key, content) VALUES (%s, %s, %s, %s)",
                    [(kb_id, *text) for text in texts],
                )
            # 一致性檢查：資料庫內的 Chunk ID 必須與本次建庫的 Chunk 完全相同。
            stored = {row[0] for row in conn.execute(
                "SELECT chunk_id FROM chunks WHERE kb_id = %s", (kb_id,)
            )}
            if stored != {c.metadata["chunk_id"] for c in chunks}:
                raise PgStoreError(f"寫入 Chunk {len(stored)} 筆與預期 {len(chunks)} 筆不一致。")
            conn.execute("UPDATE knowledge_bases SET status = 'retired' WHERE status = 'active'")
            conn.execute("UPDATE knowledge_bases SET status = 'active' WHERE id = %s", (kb_id,))
            conn.execute("DELETE FROM knowledge_bases WHERE status = 'retired'")
    return kb_id


# --- 第 4 階段：向量搜尋 ------------------------------------------------------

HNSW_DEFAULT_EF_SEARCH = 40


class PgVectorStore:
    """以 PostgreSQL 搜尋指定知識庫的向量；介面與 LangChain FAISS 的 similarity_search 相同。

    使用 cosine 距離（<=>）。每次查詢開啟一條連線，用完即關閉。
    """

    def __init__(self, settings: Settings, kb_id: uuid.UUID, embeddings: Any | None = None) -> None:
        self.settings = settings
        self.kb_id = kb_id
        self._embeddings = embeddings

    @property
    def embeddings(self) -> Any:
        if self._embeddings is None:
            from .vector_store import create_embeddings

            self._embeddings = create_embeddings(self.settings)
        return self._embeddings

    def similarity_search(self, query: str, k: int = 4) -> list[Document]:
        query_vector = np.asarray(self.embeddings.embed_query(query), dtype=np.float32)
        if query_vector.shape != (self.settings.embedding_dimension,):
            raise DenseRetrievalError(
                f"問題向量維度 {query_vector.shape[-1] if query_vector.ndim else 0} 與 EMBEDDING_DIMENSION 不符。"
            )
        try:
            with connect(self.settings) as conn, conn.transaction():
                # HNSW 為近似搜尋，最多只回傳 ef_search 筆；k 較大時需同步調高。
                conn.execute(
                    f"SET LOCAL hnsw.ef_search = {max(HNSW_DEFAULT_EF_SEARCH, int(k))}"
                )
                rows = conn.execute(
                    """
                    SELECT page_content, metadata
                    FROM chunks
                    WHERE kb_id = %s
                    ORDER BY embedding <=> %s
                    LIMIT %s
                    """,
                    (self.kb_id, query_vector, k),
                ).fetchall()
        except (PgStoreError, psycopg.Error) as exc:
            raise DenseRetrievalError("資料庫語意檢索暫時無法使用。", cause=exc) from exc
        return [Document(page_content=content, metadata=metadata) for content, metadata in rows]


# --- 第 5 階段：重開後載入 ----------------------------------------------------


@dataclass(frozen=True, slots=True)
class LoadedKnowledgeBase:
    kb_id: uuid.UUID
    filenames: list[str]
    chunks: list[Document]
    stats: dict[str, Any]
    texts: dict[str, dict[str, str]]  # kind -> {source_key: content}
    fingerprint_matches: bool


def active_knowledge_base_id(settings: Settings) -> uuid.UUID | None:
    """目前生效中的知識庫 ID；沒有知識庫時回傳 None。"""

    with connect(settings) as conn:
        row = conn.execute("SELECT id FROM knowledge_bases WHERE status = 'active'").fetchone()
    return row[0] if row else None


def load_active_knowledge_base(settings: Settings) -> LoadedKnowledgeBase | None:
    """讀回生效中的知識庫（規格 7.2）；沒有知識庫時回傳 None。

    Embedding 模型或維度不同時拋出 KnowledgeBaseMismatchError：舊向量無法與新模型的
    問題向量比較。切分等設定不同時仍可載入，以 fingerprint_matches=False 表示。
    """

    with connect(settings) as conn:
        check_schema(conn, settings)
        # 結束連線時隱含開始的交易後，才能改變隔離等級。
        conn.commit()
        # REPEATABLE READ：整個讀取看到同一個時間點的資料，讀取途中其他分頁重建也不會混到新舊資料。
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        with conn.transaction():
            kb = conn.execute(
                """
                SELECT id, embedding_model, embedding_dim, config_fingerprint, stats
                FROM knowledge_bases WHERE status = 'active'
                """
            ).fetchone()
            if kb is None:
                return None
            kb_id, model, dim, fingerprint, stats = kb
            if model != settings.embedding_model or dim != settings.embedding_dimension:
                raise KnowledgeBaseMismatchError(
                    f"資料庫中的知識庫以 {model}（{dim} 維）建立，目前設定為 "
                    f"{settings.embedding_model}（{settings.embedding_dimension} 維）；請重新建立知識庫。"
                )
            filenames = [row[0] for row in conn.execute(
                "SELECT filename FROM kb_files WHERE kb_id = %s ORDER BY position", (kb_id,)
            )]
            chunks = [
                Document(page_content=content, metadata=metadata)
                for content, metadata in conn.execute(
                    "SELECT page_content, metadata FROM chunks WHERE kb_id = %s ORDER BY position", (kb_id,)
                )
            ]
            texts: dict[str, dict[str, str]] = {kind: {} for kind in SOURCE_TEXT_KINDS}
            for kind, source_key, content in conn.execute(
                "SELECT kind, source_key, content FROM kb_source_texts WHERE kb_id = %s ORDER BY kind, source_key",
                (kb_id,),
            ):
                texts[kind][source_key] = content
    return LoadedKnowledgeBase(
        kb_id=kb_id, filenames=filenames, chunks=chunks, stats=stats, texts=texts,
        fingerprint_matches=fingerprint == config_fingerprint(settings),
    )


# --- 第 6 階段：清空知識庫 ----------------------------------------------------


def clear_knowledge_base(settings: Settings) -> int:
    """刪除資料庫中全部知識庫（規格 7.4）；回傳刪除的知識庫數量。

    ON DELETE CASCADE 會一併刪除檔案、Chunk 與預覽文字。
    """

    with connect(settings) as conn:
        check_schema(conn, settings)
        return conn.execute("DELETE FROM knowledge_bases").rowcount
