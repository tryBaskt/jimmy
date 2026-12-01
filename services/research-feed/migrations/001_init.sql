-- Research feed tables. Every statement is idempotent: the API and the worker both apply this file on start-up.
-- Keep one statement per ";" (no functions or DO blocks).

CREATE TABLE IF NOT EXISTS oauth_states (
  state         text PRIMARY KEY,
  user_id       text NOT NULL,
  expires_at    timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS mail_connections (
  user_id               text PRIMARY KEY,
  provider              text NOT NULL DEFAULT 'gmail',
  email_address         text,
  refresh_token_cipher  text NOT NULL,
  status                text NOT NULL,
  connected_at          timestamptz NOT NULL DEFAULT now(),
  updated_at            timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS mail_syncs (
  id              uuid PRIMARY KEY,
  user_id         text NOT NULL,
  status          text NOT NULL,
  window_start    timestamptz NOT NULL,
  window_end      timestamptz NOT NULL,
  emails_listed   int NOT NULL DEFAULT 0,
  research_found  int NOT NULL DEFAULT 0,
  items_scored    int NOT NULL DEFAULT 0,
  error           text,
  created_at      timestamptz NOT NULL DEFAULT now(),
  started_at      timestamptz,
  finished_at     timestamptz
);

CREATE INDEX IF NOT EXISTS mail_syncs_user_idx ON mail_syncs (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS emails (
  user_id           text NOT NULL,
  gmail_message_id  text NOT NULL,
  thread_id         text,
  sync_id           uuid REFERENCES mail_syncs(id),
  from_address      text,
  subject           text,
  received_at       timestamptz,
  screening         text NOT NULL,
  screening_reason  text,
  fetched_at        timestamptz,
  PRIMARY KEY (user_id, gmail_message_id)
);

CREATE INDEX IF NOT EXISTS emails_screening_idx ON emails (user_id, screening);

CREATE TABLE IF NOT EXISTS research_items (
  id                uuid PRIMARY KEY,
  user_id           text NOT NULL,
  gmail_message_id  text NOT NULL,
  received_at       timestamptz NOT NULL,
  s3_prefix         text NOT NULL,
  title             text NOT NULL,
  source            text,
  authors           jsonb NOT NULL DEFAULT '[]',
  doc_type          text,
  summary           text NOT NULL,
  key_points        jsonb NOT NULL DEFAULT '[]',
  companies         jsonb NOT NULL DEFAULT '[]',
  industries        jsonb NOT NULL DEFAULT '[]',
  regions           jsonb NOT NULL DEFAULT '[]',
  themes            jsonb NOT NULL DEFAULT '[]',
  macro_topics      jsonb NOT NULL DEFAULT '[]',
  call              jsonb,
  extractor_version text NOT NULL,
  created_at        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (user_id, gmail_message_id)
);

CREATE INDEX IF NOT EXISTS research_items_user_day_idx ON research_items (user_id, received_at DESC);

CREATE TABLE IF NOT EXISTS feed_items (
  user_id             text NOT NULL,
  item_id             uuid NOT NULL REFERENCES research_items(id),
  score               int NOT NULL,
  reasons             jsonb NOT NULL,
  matched             jsonb NOT NULL,
  judge_version       text NOT NULL,
  inputs_fingerprint  text NOT NULL,
  batch_seq           bigint NOT NULL,
  batch_rank          int NOT NULL,
  sync_id             uuid REFERENCES mail_syncs(id),
  scored_at           timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, item_id)
);

CREATE INDEX IF NOT EXISTS feed_items_timeline_idx ON feed_items (user_id, batch_seq DESC, batch_rank);
