# investor_profile_ai_native experiments

Local sandbox for an AI-native investor profile. Documents (CSV or PDF) are uploaded deterministically; Claude writes a short
`ai_description` of each one; then a Claude agent picks the documents worth reading, researches with market-data
tools, and writes the profile. Run it with `../investor_profile/inv_prof_env/bin/python script.py`.

- `script.py`: upload (records + local S3) -> describe, per document in parallel; then the profile.
- `investment_profile.py`: the profile agent (`read_document` + market tools, structured `InvestmentProfile` output).
- `common.py`: the models and the tools: `get_ticker_info`, `get_price_history` (Yahoo), `search_news`,
  `get_earnings_dates` (Bigdata.com, key in `JIMMY_BIGDATA_DEV`, retries rate limits) and Anthropic's server-side
  `web_search` (up to 20 searches per model call).

## Local database

- `schema.sql`: users, portfolios, tickers, uploads, documents (CHECK constraints do the type checking).
- `db.py`: creates `investor_profile_db.db` here.

```bash
python db.py           # create or upgrade
python db.py --reset   # wipe and recreate
sqlite3 investor_profile_db.db # poke around
```

From Python: `from db import connect; conn = connect()`. Rows come back as `sqlite3.Row`, and foreign keys are on.

## Local S3

`s3.py` stands in for S3: objects are files under `local_s3/<bucket>/<key>`. `put_file(path)` returns an
`s3://documents/<uuid>/<filename>` URL; `get_object(url)` returns the bytes.
