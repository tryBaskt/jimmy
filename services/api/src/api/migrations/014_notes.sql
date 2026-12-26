-- The Word documents users write in Jimmy. The files are in S3.
CREATE TABLE notes (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    text NOT NULL,
    name       text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 255),
    s3_key     text,  -- null until it's saved for the first time
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX ON notes (user_id, updated_at DESC);

-- What the agent says in the margin. Paragraphs have no lasting ID in a Word file, so each comment keeps its paragraph's text.
CREATE TABLE note_comments (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    note_id         uuid NOT NULL REFERENCES notes (id),
    paragraph       text NOT NULL,
    kind            text NOT NULL CHECK (kind IN ('QUESTION', 'MISTAKE', 'CHANGE', 'REQUEST')),
    comment         text NOT NULL,
    edits           jsonb NOT NULL DEFAULT '[]',  -- [{"old_text", "new_text"}], one for each paragraph it would change
    passage         text,  -- what it wrote, to go after the paragraph
    status          text NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'ACCEPTED', 'DISMISSED')),
    llm_model       text NOT NULL,
    prompt_versions jsonb NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT clock_timestamp(),  -- keeps the order of ones saved together
    updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX ON note_comments (note_id) WHERE status = 'OPEN';

-- Browsers can't send a login with a WebSocket, so each connection is opened with a pass that works once
CREATE TABLE socket_passes (
    pass_hash  text PRIMARY KEY,
    user_id    text NOT NULL,
    expires_at timestamptz NOT NULL
);

-- The open WebSocket connections
CREATE TABLE sockets (
    connection_id text PRIMARY KEY,
    user_id       text NOT NULL,
    endpoint      text NOT NULL,  -- where messages to it are sent
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX ON sockets (user_id);
