-- Retrieval-lab table. Applied ONLY to the Neon `lab` branch (LAB_DATABASE_URL),
-- never to the database the deployed Lambda uses.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS lab_chunks (
    id          BIGSERIAL PRIMARY KEY,
    chunking    TEXT NOT NULL,            -- 'paragraph' or 'section'
    doc_id      TEXT NOT NULL,            -- runbook file name without .md
    chunk_index INTEGER NOT NULL,
    title       TEXT NOT NULL,
    section     TEXT NOT NULL,
    content     TEXT NOT NULL,
    embedding   VECTOR(1536) NOT NULL,
    -- Keyword index: title + section + text, English stemming. Kept in sync by Postgres.
    tsv         TSVECTOR GENERATED ALWAYS AS (
                    to_tsvector('english', title || ' ' || section || ' ' || content)
                ) STORED,
    UNIQUE (chunking, doc_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS lab_chunks_tsv_idx ON lab_chunks USING gin (tsv);
CREATE INDEX IF NOT EXISTS lab_chunks_chunking_idx ON lab_chunks (chunking);

-- No HNSW index on purpose: with a few hundred rows an exact scan is fast and
-- gives perfect vector recall, so the lab measures the *ranking method*, not
-- approximation error. (An HNSW scan combined with a WHERE filter can also
-- return fewer rows than LIMIT asks for, which would skew results.)
