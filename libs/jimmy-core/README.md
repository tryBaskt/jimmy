# jimmy-core

Shared Python code that every Jimmy service installs.

| Module | Purpose |
|---|---|
| `settings.py` | Configuration from environment variables (set by ECS or Lambda); API keys from Secrets Manager |
| `llm.py` | `chat_model(role)` returns a configured Claude model for a job: `extract`, `enrich`, `classify`, `profile` |
| `db.py` | Pooled Postgres (Aurora) connections; waits for a paused Aurora Serverless cluster to wake up |
| `cache.py` | The `provider_cache` table, so each Yahoo or Bigdata.com lookup is paid for once |
| `storage.py` | Reads and writes documents in S3 |
| `crypto.py` | KMS encryption for small secrets stored in the database (Gmail refresh tokens) |
| `gmail.py` | Read-only Gmail API client for one user: list ids, metadata, full messages, attachments. Throttled to 20 requests/second (shared across threads) and retries Gmail's rate-limit 403s and 429s with backoff |
| `providers/base.py` | Interfaces the rest of the code depends on: prices, news, events |
| `providers/yahoo.py` | Yahoo Finance: daily prices and instrument details |
| `providers/bigdata.py` | Bigdata.com: news search, company lookup, earnings dates |

## Environment

| Variable | Purpose |
|---|---|
| `AWS_REGION` | Region for AWS clients |
| `DOCUMENTS_BUCKET` | S3 bucket with uploaded documents |
| `DB_HOST`, `DB_PORT`, `DB_NAME` | Aurora endpoint and database |
| `DB_SECRET_ARN` | RDS-managed secret with the database username and password |
| `ANTHROPIC_SECRET_ARN` | Secret holding the Anthropic API key |
| `BIGDATA_SECRET_ARN` | Secret holding the Bigdata.com API key |
| `GOOGLE_SECRET_ARN` | Secret holding the Google OAuth client (`{client_id, client_secret}`) |
| `TOKEN_KMS_KEY_ARN` | KMS key for stored Gmail refresh tokens |
| `JIMMY_MODEL_EXTRACT`, `_ENRICH`, `_CLASSIFY`, `_PROFILE` | Optional model overrides (defaults: Sonnet 5.5, Sonnet 5.5, Haiku 5.5, Opus 5.5) |

## Adding a data source

Implement the matching interface in `providers/base.py` in a new module under `providers/`.
Services take providers through those interfaces, so nothing else changes.
