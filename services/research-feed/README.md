# research-feed

Reads research from the user's Gmail, scores it against their profile, and builds the "For you" timeline.
Spec: [`docs/research-feed-plan.md`](../../docs/research-feed-plan.md). Runs in AWS only: one Fargate task per sync,
started by the dispatcher Lambda from the sync queue.

## How a sync works

1. The web app calls `POST /feed/refresh` (on sign-in and on **Refresh**). The API creates a sync (`queued`) with its
   window (6 months back for the first sync; since the last successful sync, minus 1 hour, after that) and sends
   `{sync_id, user_id}` to the SQS sync queue.
2. The dispatcher (`dispatcher/handler.py`) starts a Fargate task with `SYNC_ID` and `USER_ID`.
3. The worker (`worker.py`) applies migrations and runs the LangGraph pipeline (`pipeline.py`):

| Status | What happens |
|---|---|
| `listing` | Lists Gmail message ids in the window; stores new ids as `pending` (ids already seen are skipped) |
| `screening` | Reads sender, subject and snippet; Haiku decides research or not, in batches of 25 |
| `reading` | Downloads research emails and up to 3 PDFs each to S3 (`runs/<user>/research/<message>/`) |
| `extracting` | Sonnet extracts title, source, type, summary, key points, companies, industries, regions, themes, macro topics and the call |
| `scoring` | The judge scores new items against the user's context blocks and gives them a permanent timeline position; items from the last 30 days are re-judged when the judge's inputs change (position unchanged) |

Every step works from the database, so a sync also finishes anything an earlier sync left half-done. LangGraph
checkpoints after each step. If Gmail rejects the token, the connection is marked `expired` and the feed asks the
user to reconnect.

## Timeline order

Like X's "For you": each sync's new items form one batch, placed on top and sorted by score. Earlier batches never
move (`feed_items.batch_seq`, `batch_rank` are set once). The first sync is split into one batch per day.

## Layout

- `src/research_feed/`
  - `worker.py`: Fargate entry point
  - `pipeline.py`: the LangGraph graph and timeline placement
  - `models.py`: extracted fields, judgements, context blocks
  - `repository.py`: Postgres reads and writes (also reads investor-profile's `profiles`, `lots`, `transactions`)
  - `screening.py`: the research or not classifier
  - `extraction.py`: field extraction (+ Bigdata.com ticker check)
  - `judge/`: `judge.py` (batched LLM judge with a fixed rubric), `base.py` (context provider registry),
    `investor_profile.py` (profile + holdings + recent trades)
- `dispatcher/handler.py`: SQS → `ecs:RunTask`
- `migrations/001_init.sql`: tables (idempotent; applied by the worker and by the API on cold start)
- `Dockerfile`: worker image (build from the repo root)

## Extending the judge

Add a module under `judge/` with a `@register` class that implements `ContextProvider.build(user_id)` and returns a
`ContextBlock` (or `None`). The judge lists every block it receives and tags reasons with the block's name. Nothing
else changes. This is where the interaction profile plugs in next.

## Configuration

Set on the task definition by `infra/stacks/research-feed`; see `libs/jimmy-core/README.md`. Gmail access needs
`GOOGLE_SECRET_ARN` and `TOKEN_KMS_KEY_ARN`.
