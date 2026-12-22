# services

Python 3.14.

- `api/`: the main backend service (FastAPI on ECS). Today it handles plug-ins.
- `gateway/`: the Lambda between API Gateway and the services. It starts a stopped service, answers 503 while it starts,
  and tells services who is signed in.
- `../libs/jimmy-common/`: what every service shares: the app setup, idle shutdown, database, and key encryption.

| Request | What it does |
|---|---|
| `GET /plugins` | Lists the plug-ins, with the last 4 characters of the user's key for the ones they've connected |
| `PUT /plugins/{id}/key` | Saves the user's key, encrypted. Also reconnects a removed plug-in. |
| `DELETE /plugins/{id}/key` | Marks the user's row `INACTIVE` and erases the key |

Keys aren't tested with the provider before they're saved.

**Background jobs** must run inside `with idle.busy():`, or the service can shut down in the middle of one.

**To change a table or add a plug-in**, add the next numbered file in `api/src/api/migrations/`; it runs when the service
starts. Never edit one that has been deployed. A plug-in also needs its logo in `web/public/logos/`.

## Run and test on your computer

No Docker or AWS needed. From the repo root:

```bash
python3.14 -m venv .venv && .venv/bin/pip install -e libs/jimmy-common -e 'services/api[dev,local]'
```

```bash
.venv/bin/python services/api/local.py
```

```bash
.venv/bin/pytest services/api
```

```bash
.venv/bin/pytest services/gateway
```
