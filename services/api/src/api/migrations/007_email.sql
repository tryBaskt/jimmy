CREATE TABLE email_accounts (
    id                    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id               text NOT NULL,
    provider              text NOT NULL CHECK (provider IN ('GMAIL')),
    email                 text NOT NULL,
    encrypted_credentials bytea,
    status                text NOT NULL CHECK (status IN ('ACTIVE', 'NEEDS_SIGN_IN', 'INACTIVE')),
    -- The same for all of a user's accounts with one provider
    scan_frequency        text NOT NULL DEFAULT 'DAILY' CHECK (scan_frequency IN
                          ('EVERY_4_HOURS', 'EVERY_8_HOURS', 'DAILY', 'WEEKLY', 'EVERY_2_WEEKS', 'MONTHLY')),
    -- When the user first had both this account and an LLM key. Older emails are never read.
    scan_since            timestamptz,
    created_at            timestamptz NOT NULL DEFAULT now(),
    updated_at            timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, provider, email),
    CHECK ((status = 'INACTIVE') = (encrypted_credentials IS NULL))
);

CREATE TABLE email_scans (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email_account_id uuid NOT NULL REFERENCES email_accounts (id),
    status           text NOT NULL DEFAULT 'RUNNING' CHECK (status IN ('RUNNING', 'DONE', 'FAILED')),
    scanned_from     timestamptz NOT NULL,
    scanned_to       timestamptz NOT NULL,
    fetched_at       timestamptz,  -- when all its emails were saved to S3
    emails_found     integer,
    error            text,
    claimed_at       timestamptz,  -- when a Lambda last started on it
    started_at       timestamptz NOT NULL DEFAULT now(),
    finished_at      timestamptz,
    CHECK (status <> 'FAILED' OR error IS NOT NULL)
);

CREATE UNIQUE INDEX ON email_scans (email_account_id) WHERE status = 'RUNNING';
CREATE INDEX ON email_scans (email_account_id, scanned_to DESC) WHERE status = 'DONE';

-- Every PDF found in an email, attached or behind a link
CREATE TABLE email_papers (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email_account_id  uuid NOT NULL REFERENCES email_accounts (id),
    email_scan_id     uuid NOT NULL REFERENCES email_scans (id),
    message_id        text NOT NULL,
    url               text,  -- empty for an attached PDF
    file_name         text NOT NULL,
    status            text NOT NULL DEFAULT 'PENDING' CHECK (status IN
                      ('PENDING', 'SAVED', 'DUPLICATE', 'NOT_RESEARCH', 'SKIPPED', 'FAILED')),
    reason            text,  -- why it wasn't saved
    research_paper_id uuid REFERENCES research_papers (id),  -- the saved paper, or the one it duplicates
    retry_until       timestamptz NOT NULL DEFAULT now() + interval '3 days',
    created_at        timestamptz NOT NULL DEFAULT clock_timestamp(),  -- keeps their order in the email
    updated_at        timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX ON email_papers (email_account_id, message_id);
CREATE INDEX ON email_papers (updated_at) WHERE status = 'PENDING';

-- Gmail is connected by signing in, not with a key
ALTER TABLE plugins ALTER COLUMN key_url DROP NOT NULL;
INSERT INTO plugins (id, name, description, logo_file, background_color, key_url) VALUES
    ('gmail', 'Gmail', 'Research papers from email', 'gmail.svg', '#f1f3f4', NULL);
