# Research feed: brainstorm and starting brief

Next step for Jimmy: use the investor profile to recommend the research arriving in the user's **Gmail**, shown
as a **Twitter-like feed**: part recommendation engine, part timeline (newest research at the top).

No code yet. This document has two parts:
1. What we already decided and learned (from the investor-profile build), so tomorrow starts from the same place.
2. The brainstorm for the research feed, with the open decisions to settle first.

---

## Part 1: Where we are (decisions and lessons so far)

### Product
- **Who it's for:** portfolio managers who get a lot of research by email and can't filter it.
- **Idea:** Jimmy learns the user from their trading, then picks the research they would care about.
- **Order:** investor profile first (done), research recommendations next (this doc).
- **Comparable products** (from memory, not researched): AlphaSense, Bloomberg and FactSet alert on keywords and
  watchlists but don't learn the user or work from the inbox. Hebbia and Rogo answer questions rather than push
  research. Jimmy's angle: works from the inbox, learns the profile, explains every match.
- **Recommendation engine notes** are in the root `README.md` (how TikTok/YouTube-style engines map to Jimmy). Main
  conclusion: a PM gets roughly 100–500 research emails a day, not millions of items, so no heavy funnel is needed.
  Score every email with an LLM against the profile; add weights learned from feedback later.

### How we work (preferences to keep)
- **Brief answers**; detail only on request.
- **Only build what we've agreed.** No extra buttons, flows, questions or labels (we removed "Edit profile",
  feedback questions, version labels and the allocation chart for this reason). Mention extras in one line instead.
- **Ground-up build:** don't reuse the parked idea-to-hypothesis code.
- **Branch flow:** branch from `dev2` → PR → merge with a merge commit → delete the branch. `dev2` is protected
  (PR plus the `verify` check). Sometimes the user wants the PR raised but **not merged**.
- **Update READMEs** with every change. The root `README.md` is tracked and has a **BUGS** section for known,
  deferred bugs.
- **Never run anything locally:** everything runs in AWS. Local use is limited to lint, build and offline checks.
- Explain designs simply, with plain terms first (we spent time on enricher vs add-on, trade vs position, lot,
  trigger, cheap vs expensive runs).

### Stack and infrastructure (live in dev2)
- **Python + LangChain/LangGraph with Anthropic models.** Opus 5.5 for writing, Sonnet 5.5 for extraction and
  per-item judging, Haiku 5.5 for cheap classification. All configured in `libs/jimmy-core/llm.py`.
- **Data sources: Bigdata.com and Yahoo Finance only.** A macro calendar may come later; no other vendors.
- **Code layout:** `libs/jimmy-core` (shared), `services/<name>` (one deployable each), `infra/stacks/<name>` (one
  Terraform stack and one deploy job each).
- **AWS:** Cognito sign-in → CloudFront web app → API Gateway + Lambda (RDS Data API) → SQS → dispatcher Lambda →
  one Fargate task per run (scales to zero) → Aurora Serverless v2 Postgres (scales to zero, wakes in about 15s).
- **Progress UX:** runs have statuses; the web app polls `GET /runs/{id}` with event ids and moves on automatically
  when a run succeeds.
- **IAM:** the deploy role and permissions boundary are hand-made with naming patterns (`jimmy-dev2-*-api`,
  `-worker`, `-execution`, `-runtime`, buckets `jimmy-dev2-*-runs-<account>`). New services must follow them; extra
  permissions go in `infra/bootstrap/dev2/` (managed policy `jimmy-dev2-investor-profile-deploy`, boundary v2).
  The deploy role cannot delete the database, on purpose.
- **API keys:** GitHub environment secrets (`ANTHROPIC_API_KEY`, `BIGDATA_API_KEY`) are copied into Secrets Manager
  at deploy time. Claude never handles credential values.

### Investor profile (what the feed can use)
- **Pipeline:** parse → classify → enrich → write profile, with plug-ins everywhere (parsers, enrichers, data
  providers, profile sections). Enrichers run per trade, per position or per portfolio, and are reused while their
  inputs are unchanged. An `importance` score gates the expensive `news_trigger` enricher.
- **Profile contents:** summary; style, risk and behavior claims, each citing evidence; and **research interests**:
  themes, macro, industries and regions, with **no individual holdings** (by design).
- **Also available, not shown in the UI:** current holdings and lots (`lots` table), the allocation, trigger patterns
  (what the user reacts to, such as earnings or price drops), and recurring-buy detection.
- **UI rules:** the profile has no visible versions ("Updated <date>" only). Nav has only "Profile". The documents
  table is paginated at 10 per page (PR #39, open).
- **Known bug:** a statement that dates a correction differently from the CSV creates a duplicate trade (SPY, about
  $500). Recorded under BUGS in the root README, not fixed.

---

## Part 2: Research feed brainstorm

### The experience we want
A feed page like Twitter:
- **Timeline:** research is ordered by when it arrived, newest at the top, so nothing important gets buried.
- **Recommendation engine:** the feed is personal. It only shows research that matters to this user, and each item
  says *why* it's there.
- **Live:** new research appears within minutes, with a "3 new" prompt like Twitter's, using the same polling
  pattern as run progress.

The tension to resolve: a pure timeline ignores relevance, and a pure ranking breaks "newest first". Options are under
Decision 3.

### How it works end to end

```
Gmail ──► 1. Connect ──► 2. Fetch new mail ──► 3. Is it research? ──► 4. Understand it ──► 5. Match to profile ──► 6. Feed
                                                     (cheap)           (item enrichers)     (score + reasons)     (timeline)
```

#### 1. Connecting Gmail
| Option | How | Pros | Cons |
|---|---|---|---|
| **A. Gmail API with OAuth** | Google sign-in consent, read-only scope; Jimmy reads the inbox | Sees everything, including backfill of past mail; the user does nothing after connecting | `gmail.readonly` is a Google **restricted scope**: fine for testing (up to 100 test users), but production needs Google verification and a security assessment (weeks, costs money). We would store refresh tokens securely |
| **B. Forwarding address** | The user sets a Gmail filter to auto-forward research to `<user>@in.jimmy...`; AWS SES receives it | No Google approval; the user controls exactly what is shared; simple and cheap | Setup friction (filters, a forwarding confirmation code); no backfill; misses research the filter doesn't catch |
| **C. Both** | B now, A when approved | Ships quickly and upgrades later | Two intake paths to maintain |

User here: Lets do option A

For a single PM in testing, **A in Google "testing" mode** is the quickest way to get a real feed from real mail.
Decide whether production should use A or B.

Fetching new mail (with option A):
- **Push:** Gmail `users.watch` → Google Pub/Sub → an HTTPS endpoint (API Gateway) → SQS. Near real-time, but needs a
  Google Cloud project with Pub/Sub plus a renewal job (watches expire after 7 days).
- **Poll:** a scheduled Lambda (for example every 5 minutes) calls Gmail `history.list` from the last history id.
  Simpler, a few minutes of delay, almost free.
- **Backfill on connect:** the last N days (for example 30) so the feed isn't empty on day one.

#### 2–3. Is it research? (cheap filter)
Most mail is not research. A layered filter keeps costs down:
1. **Sender rules:** known research senders (broker domains, research platforms such as Bloomberg, Refinitiv,
   Smartkarma, Substack newsletters). The user's own allow and block list grows over time.
2. **Heuristics:** PDF attachments, research disclaimers ("This material is for institutional investors…"),
   rating language, ticker patterns, Gmail categories.
3. **Haiku classifier** for the rest: research / not research / unsure, with a short reason.

User here: I think we should just have a manually triggered email refresh. So when the user logs in, we check their emails and ingest
the relevent research emails. Then whenever the user presses the refresh button, we check their email again for anything new. We will 
check 6 months back for emails at the first ingestion. Then we will check the time of the latest ingestion and the current time to get
the new emails. We should store relevent emails on our side so that fetches will be faster.

#### 4. Understanding each research item (item enrichers)
Reuse the plug-in pattern from the profile: **item enrichers**, each answering one question about a research
email, stored and reused the same way.
| Item enricher | Answers | How |
|---|---|---|
| `extract` | Clean text from HTML, the attached PDF and the title | Code, plus Claude for PDFs |
| `entities` | Which companies and tickers | Claude extraction checked against Bigdata.com company lookup |
| `topics` | Industries, regions, themes, macro topics | Claude, using the **same vocabulary as the profile's research interests** so they can be matched |
| `doc_type` | Initiation, rating change, earnings preview or review, macro, strategy, thematic, flash note | Claude (Haiku) |
| `the_call` | Rating, price target, direction, change vs before | Claude |
| `summary` | Two-line summary | Sonnet |
| `urgency` | Time-sensitive? (earnings tomorrow, a rating change today) | Rules plus Bigdata.com events calendar |
| `duplicates` | Is this the same story another broker already sent? | Embedding or Claude comparison of recent items |

Links to research portals usually need the broker's login, so we work from the email body and attachments and link
back to the email in Gmail.

Users here: What is doc_type? For now, lets not worry about stories/research on the same topics (so dont worry about duplicates)

#### 5. Matching research to the profile
Signals, strongest first:
1. **Direct holdings:** the research names a stock or fund the user holds (from `lots`). Holdings aren't in the
   profile's research interests by design, but the feed can still use them.
2. **Research interests:** overlap with themes, macro, industries and regions.
3. **Recently traded or exited names.**
4. **Behavior:** what the user acts on, from `trigger_patterns` (for example, boost earnings notes for someone who
   trades around earnings).
5. **Urgency and novelty:** a rating change or new initiation outranks a routine recap; a duplicate of a story
   already shown ranks lower.
6. **Source trust:** later, from feedback (which brokers the user opens).

Scoring options:
- **Rules:** weighted sum of matches, like the `importance` enricher. Transparent and cheap.
- **LLM judge:** Sonnet reads the item summary plus a compact profile and returns a score from 0 to 100 with
  1–2 reasons ("You hold VTIP; this is about inflation-protected bonds"). Best quality and explains itself; costs a
  few cents per item.
- **Hybrid (likely best):** rules shortlist and set a floor; the LLM judges the shortlist and writes the reason.

Every feed item shows its **reasons**, which is our key difference from other products.

User here: I think the LLM judge is a good option. Note on how we are constructing the timeline: I want the scoring to 
be extensible in the future. Say we want to include other inputs (not just the investor profile) to determine if a story/
research should be rated higher, I think a LLM judge would be the easiest way to do that. For example, After we are able
to get this timeline working, the next task is going to be to build an ever-evolving interaction profile, which is based
on the stories/research the user engages with. So the rec engine is going to be using both these profiles to suggest stories
at that point.

#### 6. Timeline + recommendations (the Twitter part)
See Decision 3. Whatever we choose, items are stored with `received_at`, a `score`, `reasons` and a `status`
(shown, hidden).

#### 7. Learning from the user (later, only once agreed)
- **Implicit signals:** opened the item, opened it in Gmail, time spent.
- **Explicit signals:** more like this, less like this, mute a sender.
- These adjust weights and, eventually, feed back into the profile. As we agreed, none of this is built until we
  design it together.

User here: Yes we will do the Interaction profile after we set up the initial pipeline from gmail to jimmy based
on investor profile.

### Data (tables to think about)
- `mail_connections`: user, provider, encrypted refresh token reference, last history id, status
- `emails`: Gmail message id, thread id, from, subject, received_at, is_research, classifier reason
- `research_items`: email id, title, broker, author, doc type, summary, extracted text location (S3)
- `item_enrichments`: same idea as `enrichments`, keyed by item
- `feed_items`: user, item, score, reasons, received_at, shown or hidden
- Later: `feedback`

### Infrastructure (fits what's live)
- **New service** `services/research-feed` and stack `infra/stacks/research-feed`, following the naming patterns.
- **Intake:** a scheduled poller Lambda (or a Pub/Sub push endpoint) → SQS → a **Lambda** per email for short
  ones, or a **Fargate task** for PDFs and backfill batches (both scale to zero).
- **Secrets:** Google OAuth client secret in Secrets Manager; refresh tokens encrypted (KMS) in Aurora or Secrets
  Manager.
- **API:** `GET /feed?before=<cursor>` (page through the timeline), `GET /feed/new?since=<id>` (the "3 new"
  prompt), connect and disconnect Gmail.
- **IAM additions** in `infra/bootstrap/dev2/` again (EventBridge Scheduler, any new secrets and queues).

User here: Will have to redo a little based on my comments

### Cost (rough, to check)
At about 300 emails a day: the cheap filter drops most of them. If about 100 are research, extraction and matching
with Sonnet costs roughly cents per item, so a few dollars a day per user. The poller, Lambdas and SQS are close to
free at this size. Backfilling 30 days is a one-off cost of a similar order.

User here: Will have to redo a little based on my comments

### Security and compliance
- Gmail read access is sensitive: request the smallest scope, encrypt tokens, let the user disconnect and delete
  everything, and keep audit logs.
- **Emails are data, never instructions:** every prompt treats email content as untrusted (prompt injection).
- **Research licensing (MiFID II):** store summaries and extracted fields and link to the original email; be careful
  about keeping or redistributing full broker PDFs.
- Google's restricted-scope review is the main blocker for production with option A.

### Risks
- **Google verification** time and cost for `gmail.readonly`.
- **Profile coverage:** a profile built from Robinhood ETF activity is broad; PMs' real books may be institutional
  (we may need other ways to input holdings later).
- **Over-filtering:** hiding something important. We may need a way to see everything (Decision 3).
- **Duplicate stories** from many brokers flooding the feed.

---

## Decisions to make first (tomorrow)
1. **Gmail connection:** Gmail API with OAuth (testing mode now), a forwarding address, or both? answered above
2. **Fetching:** poll every few minutes, or Pub/Sub push? How many days to backfill? answered above
3. **Timeline design:**
   - (a) **Two tabs like Twitter:** "For you" (ranked by relevance and freshness) and "Latest" (all research,
     newest first, with a relevance badge). Just the For You
   - (b) **One timeline**, newest first, showing only items above a relevance threshold, each with its reasons.
   - (c) **One timeline**, newest first, with a short "Top for you" strip at the top. Lets order just by day, then within each day, lets order by relevance
4. **What counts as research:** start with sender rules plus the classifier, or let the user pick senders? LLM decides
5. **Matching approach:** rules, LLM judge, or hybrid? LLM judge
6. **Item page:** open the email in Gmail only, or show Jimmy's summary page with a Gmail link? Jimmy's summary page with a Gmail link
7. **Feedback in v1:** none (as agreed so far), or a minimal "less like this"? None
8. **Nav:** add "Feed" next to "Profile"? Yes

## Proposed v1 (once decided)
1. Connect Gmail (option chosen), backfill 30 days, then poll every 5 minutes.
2. Cheap research filter (sender rules plus Haiku).
3. Item enrichers: extract, entities, topics, doc_type, summary, duplicates.
4. Hybrid matching with reasons.
5. Feed page: newest first (timeline design chosen), "N new" prompt, cards with title, broker, time, summary,
   reasons and an "Open in Gmail" link, paginated.
6. Infra: `research-feed` service and stack, IAM additions, deploy job.
