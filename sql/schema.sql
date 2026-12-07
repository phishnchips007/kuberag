CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS runbook_chunks (
    id BIGSERIAL PRIMARY KEY,
    source_key TEXT NOT NULL,
    source_etag TEXT NOT NULL,
    chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
    content TEXT NOT NULL,
    embedding VECTOR(1536) NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (source_key, source_etag, chunk_index)
);

CREATE INDEX IF NOT EXISTS runbook_chunks_source_key_idx
    ON runbook_chunks (source_key);

CREATE INDEX IF NOT EXISTS runbook_chunks_embedding_hnsw_idx
    ON runbook_chunks USING hnsw (embedding vector_cosine_ops);
