-- Local SQLite schema for investor-profile experiments.
-- Idempotent: safe to run repeatedly.
-- SQLite doesn't enforce declared types, so CHECK constraints do the type checking.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
  id          UUID PRIMARY KEY CHECK (length(id) = 36),
  email       TEXT UNIQUE CHECK (email LIKE '%_@_%'),
  created_at  DATETIME CHECK (datetime(created_at) IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS portfolios (
  id        UUID PRIMARY KEY CHECK (length(id) = 36),
  user_id   UUID NOT NULL REFERENCES users(id) CHECK (length(user_id) = 36),
  name      TEXT,
  strategy  TEXT
);

CREATE TABLE IF NOT EXISTS tickers (
  id            UUID PRIMARY KEY CHECK (length(id) = 36),
  ticker        TEXT UNIQUE NOT NULL CHECK (length(ticker) <= 10),
  description   TEXT,
  created_at    DATETIME CHECK (datetime(created_at) IS NOT NULL),
  version       INTEGER
);

CREATE TABLE IF NOT EXISTS ticker_descriptions (
  ticker_id    UUID NOT NULL REFERENCES tickers(id) CHECK (length(ticker_id) = 36),
  version      INTEGER NOT NULL,
  description  TEXT,
  created_at   DATETIME CHECK (datetime(created_at) IS NOT NULL),
  PRIMARY KEY (ticker_id, version)
);

CREATE TABLE IF NOT EXISTS uploads (
  id            UUID PRIMARY KEY CHECK (length(id) = 36),
  portfolio_id  UUID NOT NULL REFERENCES portfolios(id) CHECK (length(portfolio_id) = 36),
  created_at    DATETIME CHECK (datetime(created_at) IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS documents (
  id                    UUID PRIMARY KEY CHECK (length(id) = 36),
  type                  TEXT NOT NULL CHECK (type IN ('csv')),
  status                TEXT NOT NULL CHECK (status IN ('pending','uploading','completed','error')),
  error_reason          TEXT,
  classification        TEXT NOT NULL CHECK (classification IN ('pending','account_activity','unknown')),
  ai_description        TEXT,
  s3_url                TEXT
);

CREATE TABLE IF NOT EXISTS uploads2documents (
  upload_id    UUID NOT NULL REFERENCES uploads(id) CHECK (length(upload_id) = 36),
  document_id  UUID NOT NULL REFERENCES documents(id) CHECK (length(document_id) = 36),
  PRIMARY KEY (upload_id, document_id)
);

CREATE TABLE IF NOT EXISTS account_activity_documents (
  document_id   UUID PRIMARY KEY NOT NULL REFERENCES documents(id) CHECK (length(document_id) = 36),
  status        TEXT CHECK (status IN ('classifying','classified','parsing','parsed','completed','error')),
  error_reason        TEXT
);


CREATE TABLE IF NOT EXISTS account_activity_transactions (
  id                UUID PRIMARY KEY CHECK (length(id) = 36),
  date              DATE CHECK (date = date(date)),
  ticker_id         UUID REFERENCES tickers(id) CHECK (length(ticker_id) = 36),
  transaction_code  VARCHAR(10) CHECK (length(transaction_code) <= 10),
  description       TEXT,
  quantity          DOUBLE,
  price             DOUBLE,
  amount            DOUBLE,
  document_id       UUID NOT NULL REFERENCES account_activity_documents(document_id) CHECK (length(document_id) = 36)
);

CREATE TABLE IF NOT EXISTS ticker_day_enrichments(
  id                UUID PRIMARY KEY CHECK (length(id) = 36),
  enrichment_type   TEXT,
  date              DATE CHECK (date = date(date)),
  ticker_id         UUID REFERENCES tickers(id) CHECK (length(ticker_id) = 36),
  version           INTEGER,
  created_at        DATETIME CHECK (datetime(created_at) IS NOT NULL),
  data              TEXT CHECK (json_valid(data)),
  UNIQUE (enrichment_type, ticker_id, version, date)
);

CREATE INDEX IF NOT EXISTS ticker_day_enrichments_lookup ON ticker_day_enrichments (ticker_id, date, version);

CREATE TABLE IF NOT EXISTS investment_profiles (
  id            UUID PRIMARY KEY CHECK (length(id) = 36),
  portfolio_id  UUID NOT NULL REFERENCES portfolios(id) CHECK (length(portfolio_id) = 36),
  version       INTEGER NOT NULL,
  data          TEXT NOT NULL CHECK (json_valid(data)),      -- the profile
  evidence      TEXT NOT NULL CHECK (json_valid(evidence)),  -- the evidence lines its claims cite (E1, E2, ...)
  created_at    DATETIME CHECK (datetime(created_at) IS NOT NULL),
  UNIQUE (portfolio_id, version)
);

-- CREATE TABLE IF NOT EXISTS monthly_report_documents (
--   document_id UUID PRIMARY KEY REFERENCES documents(id)
-- )

-- CREATE TABLE IF NOT EXISTS monthly_report_transactions(
--   id                UUID PRIMARY KEY,
--   date             DATE,
--   ticker            VARCHAR(10),
--   transaction_code  VARCHAR(10),
--   description       TEXT,
--   quantity          DOUBLE,
--   price             DOUBLE,
--   amount            DOUBLE,
--   document_id       UUID REFERENCES account_activity_documents(document_id)
-- )
