# investor-profile

Builds an investor profile from a user's uploaded account statements. Runs in AWS only: a Fargate task per run,
started by the dispatcher Lambda from the run queue.

## How a run works

1. The web app uploads files through the API (pre-signed S3 URLs) and calls `POST /runs`.
2. The API creates the run (`queued`) and sends `{run_id, user_id}` to the SQS run queue.
3. The dispatcher Lambda (`dispatcher/handler.py`) starts one Fargate task with `RUN_ID` and `USER_ID`.
4. The worker (`worker.py`) applies migrations and runs the LangGraph pipeline (`pipeline.py`), checkpointing to
   Postgres after every step so a crashed task resumes where it stopped:

| Status | Step | What happens |
|---|---|---|
| `parsing` | `parse` | Reads each new document from S3 with the matching parser; stores new transactions (rows already on file are skipped) and the period each document covers |
| `classifying` | `classify` | Labels unknown transaction codes (Haiku), removes cancelled orders, rebuilds FIFO lots from the full history |
| `enriching` | `enrich` | Runs every enricher; results are stored and reused while their inputs are unchanged |
| `writing_profile` | `write_profile` | Opus writes the profile from enricher summaries (each claim cites evidence); the validator checks it, with one retry |
| `succeeded` / `failed` | | The web app stops polling and shows the profile or the error |

Each step writes progress messages to `run_events`, which the web app polls.

## Layout

- `src/investor_profile/`
  - `worker.py`: Fargate entry point
  - `pipeline.py`: the LangGraph graph
  - `models.py`: transactions, lots, positions, portfolio
  - `repository.py`: Postgres reads and writes; applies migrations
  - `progress.py`: run status and progress events
  - `classify.py`: transaction codes, merging documents, cancelled orders
  - `positions.py`: FIFO lots (partial sales split a lot) and positions
  - `parsers/`: one module per broker format (`robinhood_csv.py`, `robinhood_pdf.py`); register with `@register`
  - `enrichers/`: `base.py` (template and registry), `runner.py` (order, parallelism, reuse), `marketdata.py`
    - `trade/`: `price_setup`, `outcome`, `earnings_proximity`, `importance` (0-100 score, recurring buys), `news_trigger` (Sonnet + Bigdata.com, important trades only)
    - `position/`: `lot_behavior`
    - `portfolio/`: `allocation`, `risk_style`, `trigger_patterns`
  - `profile/`: `sections.py` (profile sections and research interests), `writer.py`, `validator.py`
- `dispatcher/handler.py`: SQS → `ecs:RunTask`
- `migrations/001_init.sql`: tables (idempotent; applied by the worker and by the API on cold start)
- `Dockerfile`: worker image (build from the repo root)

## Extending

- **New broker format**: add a parser module under `parsers/` and import it in `parsers/base.py`.
- **New fact about trades, positions or the portfolio**: add an enricher module under `enrichers/trade|position|portfolio/`
  with `@register`. Bump `version` when its logic changes.
- **New profile section**: add a `SectionSpec` to `profile/sections.py`.
- **New data source**: implement a provider in `libs/jimmy-core/src/jimmy_core/providers/`.

## Configuration

Environment variables are set on the task definition by `infra/stacks/investor-profile`; see
`libs/jimmy-core/README.md` for the full list. API keys come from Secrets Manager, filled by the deploy workflow from
the GitHub environment secrets `ANTHROPIC_API_KEY` and `BIGDATA_API_KEY`.
