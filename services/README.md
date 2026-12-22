# services

Python 3.14.

- `api/`: the main backend service (FastAPI on ECS). Today it handles plug-ins and the watchlist.
- `gateway/`: the Lambda between API Gateway and the services. It starts a stopped service, answers 503 while it starts,
  and tells services who is signed in.
- `../libs/jimmy-common/`: what every service shares: the app setup, idle shutdown, database, key encryption, and
  the plug-ins (`plugins/`, one file each).

| Request | What it does |
|---|---|
| `GET /plugins` | Lists the plug-ins, with the last 4 characters of the user's key for the ones they've connected |
| `PUT /plugins/{id}/key` | Tests the key with the provider, then saves it encrypted. Also reconnects a removed plug-in. Answers 400 if the provider rejects the key, and 502 if it can't be tested; nothing is saved either way. |
| `GET /plugins/models` | Asks each LLM provider which models the user's saved keys can use right now. Also lists the providers that rejected their key, or couldn't be reached. |
| `DELETE /plugins/{id}/key` | Marks the user's row `INACTIVE` and erases the key |
| `GET /watchlist` | Lists the user's ideas, newest first |
| `POST /watchlist` | Checks the idea and names it (at most 20 characters), then saves it. Answers 400 with a reason if it isn't a research idea, 409 if the user's keys can't use the chosen model, and 502 if either can't be checked; nothing is saved in any of those cases. |
| `DELETE /watchlist/{id}` | Marks the idea `INACTIVE` |

The test is a free request that only reads (`key_check` in each plug-in's file). It shows that a key works, not that the account has
credit left.

**Kimi K3** on Bedrock checks and names ideas (`api/src/api/idea_check.py`, with its instructions at the top). That goes on Jimmy's
AWS bill, not the user's key. The user's chosen model is saved with the idea, for checking research against it later.

Anthropic lists only LLMs, with names. OpenAI lists every kind of model with no type, so `openai.py` picks the LLMs by their id and
leaves out dated copies. If OpenAI starts naming models differently, update the patterns there.

**Background jobs** must run inside `with idle.busy():`, or the service can shut down in the middle of one.

**To change a table**, add the next numbered file in `api/src/api/migrations/`; it runs when the service
starts. Never edit one that has been deployed.

**To add a plug-in:**

1. Add its file to `plugins/` in `jimmy-common`, and list it in `PLUGINS` there. An LLM provider also needs `read_models`.
2. Add its row to the `plugins` table with a new migration.
3. Add its logo to `web/public/logos/`.

## Run and test on your computer

No Docker needed, and AWS only for adding a watchlist idea, which asks the real Kimi K3. From the repo root:

```bash
python3.14 -m venv .venv && .venv/bin/pip install -e libs/jimmy-common -e 'services/api[dev,local]'
```

```bash
AWS_PROFILE=siby_baskt .venv/bin/python services/api/local.py
```

```bash
.venv/bin/pytest services/api
```

```bash
.venv/bin/pytest services/gateway
```
