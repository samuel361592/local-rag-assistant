"""pgvector 儲存第 2 階段測試：設定驗證、連線與 schema 檢查。

整合測試需要資料庫：設定環境變數 TEST_DATABASE_URL 才會執行，否則 skip。
例如（PowerShell）：
    $env:TEST_DATABASE_URL = "postgresql://rag:rag_local_only@127.0.0.1:5433/rag"
"""

from __future__ import annotations

import os

import pytest

from src.rag.config import Settings, load_settings
from src.rag.pg_store import (
    EXPECTED_SCHEMA_VERSION,
    PgConnectionError,
    PgSchemaError,
    check_schema,
    connect,
    describe_database,
)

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
