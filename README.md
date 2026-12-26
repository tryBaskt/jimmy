# Jimmy

AI research platform for portfolio managers, being rebuilt from the ground up. So far, users can sign up, plug in their
own Anthropic, OpenAI, Bigdata.com, and Finnhub accounts, keep a watchlist of ideas, and check research papers against it. The papers are
uploaded, or found in the user's Gmail. They can also upload a portfolio's monthly statements, and get a profile of how they invest.
Papers that fit how a portfolio is run are highlighted. Notes are Word documents they write in Jimmy, where an agent that knows their
portfolios, watchlist, and papers comments in the margin.

| Folder | What it is |
|---|---|
| [web/](web/README.md) | The website (React and TypeScript) |
| [services/](services/README.md) | The backend services (Python) |
| `libs/` | Code the services share |
| [infra/](infra/README.md) | Terraform, and how to deploy |
| `experimentation/` | Experiments, separate from the app, on the `experiment/investor-profile` branch |
| `docs/` | Designs and plans |

The system design is in [docs/plug-ins-system-design.svg](docs/plug-ins-system-design.svg), the logic flows are in
[docs/logic-flows.svg](docs/logic-flows.svg), and the frontend design is in
[docs/frontend-design.svg](docs/frontend-design.svg). How portfolio profiles are written is in
[docs/portfolio-prompts.md](docs/portfolio-prompts.md). The drawings are copies of this
[whiteboard](https://claude.ai/artifact/KSQZ5Qdg4B97w4wynPq939), one per page.

The old app was deleted from AWS on 2026-12-21, except its Cognito user pool, which the new one uses. Its last code is
commit `b0dc38f`.

# Recommendation Engine Notes

Gmail research feed: the brainstorm is in [docs/research-feed-brainstorm.md](docs/research-feed-brainstorm.md)
and the build plan in [docs/research-feed-plan.md](docs/research-feed-plan.md).

These describe the old version.

Goal: learn each portfolio manager's investor profile, then pick the research emails they'd care about.

## How big recommendation engines work (TikTok, Reels, YouTube)

1. **Candidate generation**: millions of items cut to a few thousand, using collaborative filtering
   ("people like you liked X"), embedding similarity (user and item vectors), content signals and
   fresh or trending items.
2. **Ranking**: a heavier model predicts engagement for each candidate (watch to the end, like, share,
   skip) and combines the predictions into one score.
3. **Re-ranking**: diversity, some exploration of new interests, safety rules, and dropping items
   already seen.
4. **Feedback loop**: every interaction becomes a training label. Implicit signals (watch time, skips)
   outweigh explicit likes. Models retrain continuously.

## How this maps to Jimmy

| Recommendation engine | Jimmy |
|---|---|
| User history | Investor profile from account statements: holdings, trades, style |
| Item features | A parsed research email: tickers, sector, type, broker, the call |
| Candidate generation | Filter by holdings and watchlist tickers, plus embedding similarity on themes |
| Ranking | Score relevance, urgency (rating change, earnings) and novelty |
| Re-ranking | Diversity, trusted brokers, deduplicating the same story |
| Implicit feedback | Opened, time spent reading, forwarded, ignored |
| Exploration | Occasionally show an adjacent sector or idea |

**Main difference:** a PM gets roughly 100–500 research emails a day, not millions of items, so no heavy
funnel is needed. Score every email with an LLM against the profile: it works on day one, explains each
pick, and needs no training data. Layer weights learned from feedback on top later.

**Why the profile matters:** it plays the part of TikTok's user embedding. A better profile means better
recommendations, which is why the investor-profile workflow comes first.

## Existing products (from memory; not yet researched properly)

- **AlphaSense, Bloomberg, FactSet:** research search and alerts based on watchlists and keywords. They
  don't learn the user and don't work from the inbox.
- **ONEaccess / RSRCHXchange, Visible Alpha:** research aggregation and distribution, not personal
  recommendations.
- **Hebbia, Rogo:** LLM assistants you ask questions; they don't push research to you.
- **Jimmy's angle:** works from the inbox, learns the profile, explains every match.


## BUGS

These were in the old app; the file paths refer to commit `b0dc38f`.

- **Duplicate trade when a statement dates a correction differently from the CSV** (found 2026-11-30, not fixed).
  An SPY buy on 2026-05-22 was cancelled and rebooked. The activity CSV dates all three rows 2026-05-22
  (buy $500, cancel `BCXL` $500, rebuy $499.96); the May monthly statement PDF dates the cancel and rebuy
  2026-05-28 (the processing date). Because the dates differ, `new_rows` in
  `services/investor-profile/src/investor_profile/classify.py` treats the PDF's two rows as new. The cancel then
  matches no buy on its own day, so it removes nothing, and the rebuy is counted twice: SPY is overstated by
  0.669729 shares (~$500) in `transactions` and `lots`.
  - Proposed fix: when deduping a new document, treat a row as already on file if symbol, kind, quantity and
    amount match exactly within ±7 days; then delete the two extra May rows so the next run rebuilds lots and the
    profile.

- **First API request after Aurora pauses can time out** (found 2026-12-01, not fixed).
  When Aurora has auto-paused (after 5 idle minutes) and the API Lambda starts a new container, the cold start has to
  wake the database (about 15 seconds) and then re-applies every migration statement from both services through the
  Data API (`db.migrate()` in `services/api/src/api/db.py`). Together that went past API Gateway's 29-second limit, so
  the first request returned "Internal Server Error"; the retry worked (about 8 seconds, then fast).
  - Proposed fix: keep a schema version table and only run the migration statements when the packaged version is
    newer (one cheap query on a normal cold start), and/or retry once in the web app's request helper on a 5xx.
