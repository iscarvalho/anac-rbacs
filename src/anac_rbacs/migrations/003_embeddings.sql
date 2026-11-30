CREATE EXTENSION IF NOT EXISTS vector;

ALTER TABLE provisions
    ADD COLUMN embedding vector(1024),
    ADD COLUMN embedding_model text;

-- Approximate nearest-neighbour index for cosine distance (the <=> operator).
CREATE INDEX provisions_embedding_idx ON provisions USING hnsw (embedding vector_cosine_ops);
