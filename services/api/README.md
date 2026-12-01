# api

The HTTP API the web app calls. One Python Lambda behind an API Gateway HTTP API; every route except the Gmail OAuth callback requires a
Cognito ID token (`Authorization: Bearer <token>`), and the Lambda uses the token's `sub` as the user id.

| Route | Purpose |
|---|---|
| `POST /documents` | Registers an upload and returns a pre-signed S3 URL to `PUT` the file to |
| `POST /runs` | Starts profile generation for uploaded documents: creates the run (`queued`) and sends it to the run queue |
| `GET /runs/active` | The user's unfinished run, if any, so the upload page can resume showing progress |
| `GET /runs/{id}?after=N` | Run status plus progress events after event id `N` (polled every few seconds) |
| `GET /profile` | The latest profile (or `null`), when it was updated, and the uploaded documents with download links |
| `GET /gmail/connect` | The Google consent URL (read-only Gmail) with a one-time `state` |
| `GET /gmail/callback` | **No sign-in token** (Google calls it): checks `state`, stores the KMS-encrypted refresh token, redirects to `/feed?connected=1` |
| `GET /feed/status` | Gmail connection state, whether a profile exists, the latest sync |
| `POST /feed/refresh` | Starts a research-feed sync (or returns the running one); refuses without a profile or a Gmail connection |
| `GET /feed/sync/{id}` | Sync status and counts (polled while it runs) |
| `GET /feed?after=<seq,rank>` / `?since_batch=<seq>` | Stories in timeline order (newest batch first, then relevance), 50 per page |
| `GET /feed/items/{id}` | One story: details, reasons and a Gmail link |

- Database access uses the RDS Data API, so the Lambda needs no VPC and wakes a paused Aurora cluster.
- On a cold start it applies every service's migrations (`services/*/migrations/*.sql`) (all statements are idempotent);
  Terraform packages those files into the zip under `api/migrations/<service>/`.
- No third-party dependencies: the zip is `src/` plus the migrations, deployed by `infra/stacks/api`.

## Environment

| Variable | Purpose |
|---|---|
| `DB_CLUSTER_ARN`, `DB_SECRET_ARN`, `DB_NAME` | Aurora cluster for the Data API |
| `DOCUMENTS_BUCKET` | S3 bucket for uploads (keys under `runs/<user>/documents/`) |
| `RUN_QUEUE_URL` | SQS queue the investor-profile dispatcher consumes |
| `SYNC_QUEUE_URL` | SQS queue the research-feed dispatcher consumes |
| `GOOGLE_SECRET_ARN` | Google OAuth client (`{client_id, client_secret}`) |
| `TOKEN_KMS_KEY_ARN` | KMS key that encrypts Gmail refresh tokens |
| `WEB_URL`, `API_URL` | Where to send the browser after connecting Gmail, and the base of the OAuth callback URL |
