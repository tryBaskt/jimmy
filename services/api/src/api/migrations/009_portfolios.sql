CREATE TABLE portfolios (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    text NOT NULL,
    name       text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, name)
);

-- The monthly statements uploaded to each portfolio. The profiles they lead to are in DynamoDB.
CREATE TABLE portfolio_reports (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    portfolio_id uuid NOT NULL REFERENCES portfolios (id),
    file_name    text NOT NULL,
    s3_key       text NOT NULL,
    file_hash    text NOT NULL,
    report_month text CHECK (report_month ~ '^\d{4}-\d{2}$'),  -- such as 2026-10
    status       text NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'DONE', 'FAILED')),
    problem      text,  -- why it failed, or what didn't add up
    sent_at      timestamptz,  -- when it was put on the queue
    claimed_at   timestamptz,  -- when a Lambda last started on it
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (portfolio_id, file_hash),
    CHECK (status <> 'FAILED' OR problem IS NOT NULL)
);
