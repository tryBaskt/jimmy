-- The statements a user uploads together. Their profile is written once all of them have been read.
CREATE TABLE portfolio_uploads (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    portfolio_id uuid NOT NULL REFERENCES portfolios (id),
    status       text NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'DONE', 'FAILED')),
    problem      text,  -- why its profile wasn't written
    sent_at      timestamptz,  -- when writing its profile was put on the queue
    claimed_at   timestamptz,  -- when a Lambda last started writing it
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    CHECK (status <> 'FAILED' OR problem IS NOT NULL)
);

-- Until now, each statement led to its own profile, so each gets its own upload, with the same ID
INSERT INTO portfolio_uploads (id, portfolio_id, status, problem, created_at, updated_at)
SELECT id, portfolio_id, status, CASE WHEN status = 'FAILED' THEN problem END, created_at, updated_at
FROM portfolio_reports;

ALTER TABLE portfolio_reports ADD COLUMN upload_id uuid;
-- Messages on the queue from before this change are ignored, so anything unfinished is sent again
UPDATE portfolio_reports
SET upload_id = id,
    sent_at = CASE WHEN status <> 'PENDING' THEN sent_at END,
    claimed_at = CASE WHEN status <> 'PENDING' THEN claimed_at END;
ALTER TABLE portfolio_reports ALTER COLUMN upload_id SET NOT NULL;
ALTER TABLE portfolio_reports ADD FOREIGN KEY (upload_id) REFERENCES portfolio_uploads (id);
