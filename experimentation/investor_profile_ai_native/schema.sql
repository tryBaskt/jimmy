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

CREATE TABLE IF NOT EXISTS uploads (
  id            UUID PRIMARY KEY CHECK (length(id) = 36),
  portfolio_id  UUID NOT NULL REFERENCES portfolios(id) CHECK (length(portfolio_id) = 36),
  created_at    DATETIME CHECK (datetime(created_at) IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS documents (
  id                    UUID PRIMARY KEY CHECK (length(id) = 36),
  name                  TEXT,
  upload_id             UUID NOT NULL REFERENCES uploads(id) CHECK (length(upload_id) = 36),
  type                  TEXT NOT NULL CHECK (type IN ('csv', 'pdf')),
  status                TEXT NOT NULL CHECK (status IN ('pending','uploading','completed','error')),
  error_reason          TEXT,
  ai_description        TEXT,
  s3_url                TEXT
);

