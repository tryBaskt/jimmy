-- Local SQLite schema for investor-profile experiments.
-- Idempotent: safe to run repeatedly.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
  id          UUID PRIMARY KEY,
  email       TEXT UNIQUE,
  created_at  DATETIME
);

CREATE TABLE IF NOT EXISTS portfolios (
  id        UUID PRIMARY KEY,
  user_id   UUID NOT NULL REFERENCES users(id),
  name      TEXT,
  strategy  TEXT
);

CREATE TABLE IF NOT EXISTS uploads (
  id            UUID PRIMARY KEY,
  portfolio_id  UUID NOT NULL REFERENCES portfolios(id),
  created_at    DATETIME
);

CREATE TABLE IF NOT EXISTS documents (
  id                    UUID PRIMARY KEY,
  document_type         TEXT NOT NULL CHECK (document_type IN ('pdf', 'csv')),
  document_description  TEXT NOT NULL CHECK (document_description IN ('monthly_report', 'trade_activity'))
);

CREATE TABLE IF NOT EXISTS uploads2documents (
  upload_id    UUID NOT NULL REFERENCES uploads(id),
  document_id  UUID NOT NULL REFERENCES documents(id),
  PRIMARY KEY (upload_id, document_id)
);

create TABLE IF NOT EXISTS trade_activity_documents (
  document_id   UUID PRIMARY KEY REFERENCES documents(id)

)

CREATE TABLE IF NOT EXISTS trade_activity_transactions (
  id                UUID PRIMARY KEY
  date              DATE,
  ticker            VARCHAR(10),
  transaction_code  VARCHAR(10),
  description       TEXT,
  quantity          DOUBLE,
  price             DOUBLE,
  amount            DOUBLE,
  document_id       UUID REFERENCES trade_activity_documents(id) 
);
