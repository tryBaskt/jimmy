-- When the check was put on the queue, and when a Lambda last started on it
ALTER TABLE watchlist_check
    ADD COLUMN sent_at timestamptz,
    ADD COLUMN claimed_at timestamptz;

DROP INDEX watchlist_check_created_at_idx;
CREATE INDEX ON watchlist_check (created_at) WHERE status = 'PENDING' AND sent_at IS NULL;
