-- What Jimmy can search: one row for each paper, note, idea, and portfolio, and the short pieces of text it's split into

CREATE TABLE items (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    text NOT NULL,
    type       text NOT NULL,  -- such as RESEARCH_PAPER. Each feature has its own.
    source_id  uuid NOT NULL,  -- its ID in that feature
    name       text,  -- null until it has been split for the first time
    version    int NOT NULL DEFAULT 1,  -- goes up with each change
    status     text NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'DONE', 'FAILED')),
    sent_at    timestamptz,  -- when it was put on the queue
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (type, source_id)
);

CREATE TABLE passages (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    item_id      uuid NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    user_id      text NOT NULL,
    place        text NOT NULL,  -- where in the item, such as page 6
    text         text NOT NULL,
    words        tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED,
    vector       vector(1024) NOT NULL,
    vector_model text NOT NULL,
    written_by   text NOT NULL CHECK (written_by IN ('USER', 'SOMEONE_ELSE', 'JIMMY')),
    about_user   boolean NOT NULL,  -- whether Jimmy can learn about the user from it
    item_date    date NOT NULL,
    details      jsonb NOT NULL DEFAULT '{}'
);

-- A search only looks through one user's passages, which is quick without an index on the vectors
CREATE INDEX ON passages (user_id);
CREATE INDEX ON passages (item_id);
CREATE INDEX ON passages USING gin (words);
