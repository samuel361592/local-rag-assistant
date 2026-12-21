-- PostgreSQL + pgvector 知識庫儲存 schema v1
-- 對應 docs/pgvector-storage-spec-v0.1.md 第 6 節。
-- 只在資料庫第一次建立（pgdata volume 為空）時自動執行。

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE schema_version (
    version     integer PRIMARY KEY,
    applied_at  timestamptz NOT NULL DEFAULT now()
);

-- 一次建庫 = 一筆 knowledge_base
CREATE TABLE knowledge_bases (
    id                 uuid PRIMARY KEY,
    status             text NOT NULL CHECK (status IN ('active', 'retired')),
    created_at         timestamptz NOT NULL DEFAULT now(),
    embedding_model    text NOT NULL,
    embedding_dim      integer NOT NULL,
    config_fingerprint text NOT NULL,
    stats              jsonb NOT NULL
);
-- 同一時間最多只有一個 active 知識庫
CREATE UNIQUE INDEX one_active_kb ON knowledge_bases ((status)) WHERE status = 'active';

CREATE TABLE kb_files (
    kb_id                 uuid NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
    position              integer NOT NULL,
    filename              text NOT NULL,
    source_id             text NOT NULL,
    source_content_sha256 text NOT NULL,
    PRIMARY KEY (kb_id, position)
);

CREATE TABLE chunks (
    kb_id          uuid NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
    chunk_id       text NOT NULL,
    position       integer NOT NULL,
    source_id      text NOT NULL,
    source_type    text NOT NULL,
    content_type   text NOT NULL,
    page_content   text NOT NULL,
    metadata       jsonb NOT NULL,
    embedding      vector(1024) NOT NULL,
    PRIMARY KEY (kb_id, chunk_id),
    UNIQUE (kb_id, position)
);
CREATE INDEX chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);

CREATE TABLE kb_source_texts (
    kb_id      uuid NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
    kind       text NOT NULL CHECK (kind IN ('parsed', 'ocr', 'visual', 'vlm_failure')),
    source_key text NOT NULL,
    content    text NOT NULL,
    PRIMARY KEY (kb_id, kind, source_key)
);

INSERT INTO schema_version (version) VALUES (1);
