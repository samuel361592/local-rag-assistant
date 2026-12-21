"""PostgreSQL + pgvector 知識庫儲存：連線與 schema 檢查。

對應 docs/pgvector-storage-spec-v0.1.md。目前為第 2 階段：只負責連線與確認
schema；寫入、搜尋與載入在後續階段加入。
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

import psycopg
from pgvector.psycopg import register_vector
from psycopg.conninfo import conninfo_to_dict

from .config import Settings

EXPECTED_SCHEMA_VERSION = 1


class PgStoreError(RuntimeError):
    """資料庫儲存相關錯誤；訊息不得包含密碼。"""


class PgConnectionError(PgStoreError):
    """無法連線到 PostgreSQL。"""


class PgSchemaError(PgStoreError):
    """資料庫 schema 不存在、版本不符或向量維度不符。"""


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
