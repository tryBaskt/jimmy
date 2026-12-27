-- What Jimmy will learn about each user from: what they do, and what the AI is asked and answers for them

CREATE TABLE events (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    text NOT NULL,
    action     text NOT NULL,  -- such as PAPER_OPENED
    item_id    uuid NOT NULL,  -- the paper, idea, portfolio, or note it was done to
    details    jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX ON events (user_id, created_at);

CREATE TABLE exchanges (
    id              uuid PRIMARY KEY,
    user_id         text NOT NULL,
    feature         text NOT NULL,  -- such as NOTES
    status          text NOT NULL CHECK (status IN ('DONE', 'FAILED')),
    s3_key          text NOT NULL,  -- everything the AI got, and its answer
    outcome         jsonb NOT NULL DEFAULT '{}',  -- what the user did next, such as {"<comment ID>": "ACCEPTED"}
    llm_model       text NOT NULL,
    prompt_versions jsonb NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX ON exchanges (user_id, created_at);

-- Where a comment came from. Null for older ones. Not a foreign key, because the exchange can fail to save.
ALTER TABLE note_comments ADD COLUMN exchange_id uuid;
