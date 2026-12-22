-- One row for each research paper and portfolio: would the paper interest the person behind it, given how they invest?
CREATE TABLE portfolio_checks (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    research_paper_id  uuid NOT NULL REFERENCES research_papers (id),
    portfolio_id       uuid NOT NULL REFERENCES portfolios (id),
    status             text NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'DONE', 'FAILED')),
    score              integer CHECK (score BETWEEN 0 AND 100),
    traits             jsonb,  -- the findings in the profile that the paper fits
    explanation        text,
    evidence           jsonb,
    profile_created_at timestamptz,  -- the profile it was checked against, in DynamoDB
    llm_model          text,
    error              text,
    sent_at            timestamptz,  -- when it was put on the queue
    claimed_at         timestamptz,  -- when a Lambda last started on it
    created_at         timestamptz NOT NULL DEFAULT now(),
    updated_at         timestamptz NOT NULL DEFAULT now(),
    UNIQUE (research_paper_id, portfolio_id),
    CHECK (status <> 'DONE' OR score IS NOT NULL),
    CHECK (status <> 'FAILED' OR error IS NOT NULL)
);

CREATE INDEX ON portfolio_checks (portfolio_id);
CREATE INDEX ON portfolio_checks (created_at) WHERE status = 'PENDING' AND sent_at IS NULL;
