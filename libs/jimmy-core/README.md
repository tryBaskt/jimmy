# jimmy-core

Shared Python code that every Jimmy service installs.

| Module | Purpose |
|---|---|
| `settings.py` | Configuration from environment variables (set by ECS or Lambda); API keys from Secrets Manager |
| `llm.py` | `chat_model(role)` returns a configured Claude model for a job: `extract`, `enrich`, `classify`, `profile` |
| `db.py` | Pooled Postgres (Aurora) connections; waits for a paused Aurora Serverless cluster to wake up |
| `cache.py` | The `provider_cache` table, so each Yahoo or Bigdata.com lookup is paid for once |
| `storage.py` | Reads uploaded documents from S3 |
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
| `JIMMY_MODEL_EXTRACT`, `_ENRICH`, `_CLASSIFY`, `_PROFILE` | Optional model overrides (defaults: Sonnet 5.5, Sonnet 5.5, Haiku 5.5, Opus 5.5) |

## Adding a data source

Implement the matching interface in `providers/base.py` in a new module under `providers/`.
Services take providers through those interfaces, so nothing else changes.
