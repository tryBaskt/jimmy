-- Chats with Jimmy. Each question is an exchange, which starts out PENDING and waits on a queue for the agent.

CREATE TABLE chats (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    text NOT NULL,
    name       text NOT NULL,  -- its first question, shortened
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz  -- the user and Jimmy no longer see it, but it stays saved
);

CREATE INDEX ON chats (user_id, updated_at DESC) WHERE deleted_at IS NULL;

ALTER TABLE exchanges
    ADD COLUMN chat_id uuid REFERENCES chats (id),
    ADD COLUMN sent_at timestamptz,  -- when it was put on the queue
    ADD COLUMN problem text,  -- why Jimmy didn't answer
    DROP CONSTRAINT exchanges_status_check,
    ADD CONSTRAINT exchanges_status_check CHECK (status IN ('PENDING', 'DONE', 'FAILED'));

CREATE INDEX ON exchanges (chat_id, created_at);
CREATE INDEX ON exchanges (created_at) WHERE status = 'PENDING' AND sent_at IS NULL;
