# investor_profile experiments

Local sandbox for the investor-profile feature. Git-ignored (`experimentation/` in the root `.gitignore`).

## Local database

SQLite copy of the service schema (`services/investor-profile/migrations/001_init.sql`), stdlib only.

- `schema.sql`: the tables (runs, documents, run_events, transactions, lots, enrichments, profiles, provider_cache, user_trade_activity).
  Types mapped to SQLite: uuid/date/timestamp → ISO text, numeric → real, jsonb → JSON text.
- `db.py`: creates `experiments.db` here.

```bash
python db.py           # create or upgrade
python db.py --reset   # wipe and recreate
sqlite3 experiments.db # poke around
```

From Python: `from db import connect; conn = connect()`. Rows come back as `sqlite3.Row`, and foreign keys are on.
