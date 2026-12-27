-- 002_policy_chunks.sql: the searchable pieces of the store policy documents (RAG).
--
-- Each row is one section of one policy file, with its embedding (a 384-number vector
-- from multilingual-e5-small, see src/shopmate/rag/embeddings.py).

-- pgvector adds the VECTOR type and distance operators. Supabase already has it
-- enabled (step 0.4); the pgvector/pgvector Docker image used in CI does not yet.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS policy_chunks (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_file  TEXT        NOT NULL,             -- e.g. 'returns.md', shown as the citation
    heading      TEXT        NOT NULL,             -- the section heading, e.g. 'Return window'
    chunk_index  INTEGER     NOT NULL CHECK (chunk_index >= 0),  -- position within the file
    content      TEXT        NOT NULL,             -- the text that was embedded
    -- SHA-256 of the whole source file. Re-ingesting skips files whose hash hasn't
    -- changed, so running the ingest script twice does no extra work.
    file_hash    TEXT        NOT NULL,
    embedding    VECTOR(384) NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- A file can't have two chunks at the same position: a second copy of a chunk
    -- (the classic "re-run created duplicates" bug) is rejected by the database.
    CONSTRAINT policy_chunks_file_position_key UNIQUE (source_file, chunk_index)
);

-- No vector index (HNSW / IVFFlat) on purpose: with ~60 chunks an exact scan of every
-- row takes well under a millisecond and always finds the true nearest neighbours.
-- Approximate indexes start paying off around tens of thousands of rows.

-- Same reason as in 001_init.sql: hide the table from Supabase's public Data API.
ALTER TABLE policy_chunks ENABLE ROW LEVEL SECURITY;
