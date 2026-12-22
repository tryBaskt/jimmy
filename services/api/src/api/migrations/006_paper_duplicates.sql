CREATE EXTENSION IF NOT EXISTS vector;

-- Both are empty for papers from before this
ALTER TABLE research_papers
    ADD COLUMN text_hash text,
    ADD COLUMN embedding vector(1024);

CREATE UNIQUE INDEX ON research_papers (user_id, text_hash);
