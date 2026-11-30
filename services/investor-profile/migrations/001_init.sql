-- Investor profile tables. Every statement is idempotent: the API and the worker both apply this file
-- on start-up, so it must be safe to run repeatedly. Keep one statement per ";" (no functions or DO blocks).

CREATE TABLE IF NOT EXISTS runs (
  id            uuid PRIMARY KEY,
  user_id       text NOT NULL,
  status        text NOT NULL,
  error         text,
  created_at    timestamptz NOT NULL DEFAULT now(),
  started_at    timestamptz,
  finished_at   timestamptz
);

CREATE INDEX IF NOT EXISTS runs_user_idx ON runs (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS documents (
  id            uuid PRIMARY KEY,
  user_id       text NOT NULL,
  run_id        uuid REFERENCES runs(id),
  filename      text NOT NULL,
  s3_key        text NOT NULL,
  sha256        text,
  parser        text,
  period_start  date,
  period_end    date,
  uploaded_at   timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS documents_user_idx ON documents (user_id, uploaded_at DESC);

CREATE TABLE IF NOT EXISTS run_events (
  id            bigserial PRIMARY KEY,
  run_id        uuid NOT NULL REFERENCES runs(id),
  status        text NOT NULL,
  message       text NOT NULL,
  created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS run_events_run_idx ON run_events (run_id, id);

CREATE TABLE IF NOT EXISTS transactions (
  id            text PRIMARY KEY,
  user_id       text NOT NULL,
  document_id   uuid NOT NULL REFERENCES documents(id),
  day           date NOT NULL,
  settle_day    date,
  symbol        text,
  description   text,
  code          text NOT NULL,
  kind          text NOT NULL,
  quantity      numeric,
  price         numeric,
  amount        numeric NOT NULL
);

CREATE INDEX IF NOT EXISTS transactions_user_idx ON transactions (user_id, day);

CREATE TABLE IF NOT EXISTS lots (
  id            bigserial PRIMARY KEY,
  user_id       text NOT NULL,
  symbol        text NOT NULL,
  side          text NOT NULL,
  quantity      numeric NOT NULL,
  open_day      date,
  open_price    numeric,
  open_txn_id   text REFERENCES transactions(id),
  close_day     date,
  close_price   numeric,
  close_txn_id  text REFERENCES transactions(id)
);

CREATE INDEX IF NOT EXISTS lots_user_idx ON lots (user_id, symbol);

CREATE TABLE IF NOT EXISTS enrichments (
  user_id       text NOT NULL,
  enricher      text NOT NULL,
  version       text NOT NULL,
  subject_type  text NOT NULL,
  subject_id    text NOT NULL,
  fingerprint   text NOT NULL,
  run_id        uuid REFERENCES runs(id),
  data          jsonb NOT NULL,
  summary       text,
  created_at    timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, enricher, subject_type, subject_id)
);

CREATE TABLE IF NOT EXISTS profiles (
  id            uuid PRIMARY KEY,
  user_id       text NOT NULL,
  run_id        uuid REFERENCES runs(id),
  version       int NOT NULL,
  data          jsonb NOT NULL,
  evidence      jsonb NOT NULL,
  edited_by_user boolean NOT NULL DEFAULT false,
  created_at    timestamptz NOT NULL DEFAULT now(),
  UNIQUE (user_id, version)
);

CREATE TABLE IF NOT EXISTS provider_cache (
  key           text PRIMARY KEY,
  value         jsonb NOT NULL,
  expires_at    timestamptz
);
