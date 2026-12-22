CREATE TABLE research_watchlist (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id        text NOT NULL,
    name           text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 20),
    description    text NOT NULL,
    counts         text,
    does_not_count text,
    llm_model      text NOT NULL,
    status         text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'INACTIVE')),
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX ON research_watchlist (user_id, created_at DESC) WHERE status = 'ACTIVE';
