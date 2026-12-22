# services

Python 3.14.

- `api/`: the main backend service (FastAPI on ECS). It handles plug-ins, the watchlist, and research papers.
- `gateway/`: the Lambda between API Gateway and the services. It starts a stopped service, answers 503 while it starts,
  and tells services who is signed in.
- `../libs/jimmy-common/`: what every service shares: the app setup, idle shutdown, database, key encryption, and
  the plug-ins (`plugins/`, one file each).

In `api/src/api/`, each folder holds everything about one topic, and `tests/` has the same folders:

| Folder | What's in it |
|---|---|
| `plugins/` | The plug-in requests, and what a user's saved keys give access to (`llm_access.py`) |
| `watchlist/` | The watchlist requests, and the check that names an idea (`idea_check.py`) |
| `research_papers/` | The paper requests, the files in S3 (`storage.py`), reading PDFs (`pdf.py`), and the check that a file is a research paper (`paper_check.py`) |
| `watchlist_checks/` | Papers compared with ideas: the table (`checks.py`), the model's instructions (`compare.py`), and running them in the background (`worker.py`) |
| `migrations/` | The tables |

`kimi.py` is outside them because both checks use it.

| Request | What it does |
|---|---|
| `GET /plugins` | Lists the plug-ins, with the last 4 characters of the user's key for the ones they've connected |
| `PUT /plugins/{id}/key` | Tests the key with the provider, then saves it encrypted. Also reconnects a removed plug-in. Answers 400 if the provider rejects the key, and 502 if it can't be tested; nothing is saved either way. |
| `GET /plugins/models` | Asks each LLM provider which models the user's saved keys can use right now. Also lists the providers that rejected their key, or couldn't be reached. |
| `DELETE /plugins/{id}/key` | Marks the user's row `INACTIVE` and erases the key |
| `GET /watchlist` | Lists the user's ideas, newest first |
| `POST /watchlist` | Checks the idea and names it (at most 20 characters), then saves it. Answers 400 with a reason if it isn't a research idea, 409 if the user's keys can't use the chosen model, and 502 if either can't be checked; nothing is saved in any of those cases. |
| `DELETE /watchlist/{id}` | Marks the idea `INACTIVE`, and its checks `WATCHLIST_DELETED` |
| `POST /research-papers/upload-link` | Gives the browser a link that sends one PDF (up to 25 MB) straight to S3. It works for 10 minutes. |
| `POST /research-papers` | Checks that the uploaded file is a research paper, then saves it. Answers 400 with a reason if it isn't one or can't be read, 404 if nothing was uploaded, 409 if the user already has it, and 502 if it can't be checked; nothing is saved in any of those cases. |
| `GET /research-papers` | Lists the user's papers, newest first, each with the ideas it matches by at least 50% |
| `GET /research-papers/{id}/checks` | How well the paper matches each idea, best match first |

The test is a free request that only reads (`key_check` in each plug-in's file). It shows that a key works, not that the account has
credit left.

**Kimi K3** on Bedrock checks and names ideas, and checks that uploads are research papers. The instructions are in `idea_check.py`
and `paper_check.py`. That goes on Jimmy's AWS bill, not the user's key.

**Watchlist checks** compare each paper with each idea, using the idea's own model and the user's key. Adding a paper or an idea adds
a `PENDING` row to `watchlist_check` for each pair, and the worker runs them 4 at a time. Rows still `PENDING` when the service stops
run when it next starts. A model reads up to 400,000 characters of a paper, about 130 full pages. Quotes that aren't really in the
paper are dropped. A check that fails isn't tried again.

Anthropic lists only LLMs, with names. OpenAI lists every kind of model with no type, so `openai.py` picks the LLMs by their id and
leaves out dated copies, and models from before GPT-4o, which can't answer in the format the checks need. If OpenAI starts naming models differently, update the patterns there.

**Background jobs** must run inside `with idle.busy():`, or the service can shut down in the middle of one.

**To change a table**, add the next numbered file in `api/src/api/migrations/`; it runs when the service
starts. Never edit one that has been deployed.

**To add a plug-in:**

1. Add its file to `plugins/` in `jimmy-common`, and list it in `PLUGINS` there. An LLM provider also needs `read_models`, `has_model`, and `ask`.
2. Add its row to the `plugins` table with a new migration.
3. Add its logo to `web/public/logos/`.

## Run and test on your computer

No Docker needed, and AWS only for adding an idea or a paper, which asks the real Kimi K3. From the repo root:

```bash
python3.14 -m venv .venv && .venv/bin/pip install -e libs/jimmy-common -e 'services/api[dev,local]'
```

This runs the API. `local.py` isn't in the repo, so get a copy from someone who has it:

```bash
AWS_PROFILE=siby_baskt .venv/bin/python services/api/local.py
```

These run the tests:

```bash
.venv/bin/pytest services/api
```

```bash
.venv/bin/pytest services/gateway
```
