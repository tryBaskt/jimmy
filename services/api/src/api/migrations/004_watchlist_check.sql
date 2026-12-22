CREATE TABLE watchlist_check (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    research_paper_id uuid NOT NULL REFERENCES research_papers (id),
    watchlist_id      uuid NOT NULL REFERENCES research_watchlist (id),
    llm_model         text NOT NULL,
    status            text NOT NULL DEFAULT 'PENDING'
                      CHECK (status IN ('PENDING', 'DONE', 'FAILED', 'WATCHLIST_DELETED')),
    match_pct         integer CHECK (match_pct BETWEEN 0 AND 100),
    direction         text CHECK (direction IN ('SUPPORTS', 'CONTRADICTS', 'MIXED')),
    explanation       text,
    evidence          jsonb,
    error             text,
    created_at        timestamptz NOT NULL DEFAULT now(),
    updated_at        timestamptz NOT NULL DEFAULT now(),
    UNIQUE (research_paper_id, watchlist_id),
    CHECK (status <> 'DONE' OR match_pct IS NOT NULL),
    CHECK (status <> 'FAILED' OR error IS NOT NULL)
);

CREATE INDEX ON watchlist_check (watchlist_id);
CREATE INDEX ON watchlist_check (created_at) WHERE status = 'PENDING';
