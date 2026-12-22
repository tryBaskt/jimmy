CREATE TABLE research_papers (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    text NOT NULL,
    file_name  text NOT NULL,
    s3_key     text NOT NULL,
    file_hash  text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, file_hash)
);

CREATE INDEX ON research_papers (user_id, created_at DESC);
