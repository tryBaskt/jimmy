# api

The HTTP API the web app calls. One Python Lambda behind an API Gateway HTTP API; every route requires a
Cognito ID token (`Authorization: Bearer <token>`), and the Lambda uses the token's `sub` as the user id.

| Route | Purpose |
|---|---|
| `POST /documents` | Registers an upload and returns a pre-signed S3 URL to `PUT` the file to |
| `POST /runs` | Starts profile generation for uploaded documents: creates the run (`queued`) and sends it to the run queue |
| `GET /runs/active` | The user's unfinished run, if any, so the upload page can resume showing progress |
| `GET /runs/{id}?after=N` | Run status plus progress events after event id `N` (polled every few seconds) |
| `GET /profile` | The latest profile (or `null`), when it was updated, and the uploaded documents with download links |

- Database access uses the RDS Data API, so the Lambda needs no VPC and wakes a paused Aurora cluster.
- On a cold start it applies `services/investor-profile/migrations/*.sql` (all statements are idempotent);
  Terraform packages those files into the zip under `api/migrations/`.
- No third-party dependencies: the zip is `src/` plus the migrations, deployed by `infra/stacks/api`.

## Environment

| Variable | Purpose |
|---|---|
| `DB_CLUSTER_ARN`, `DB_SECRET_ARN`, `DB_NAME` | Aurora cluster for the Data API |
| `DOCUMENTS_BUCKET` | S3 bucket for uploads (keys under `runs/<user>/documents/`) |
| `RUN_QUEUE_URL` | SQS queue the investor-profile dispatcher consumes |
