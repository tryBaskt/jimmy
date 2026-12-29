# services

Python 3.14.

- `api/`: the main backend service (FastAPI on ECS). It handles users, plug-ins, the watchlist, research papers, email accounts, portfolios, notes, and chats with Jimmy.
  Five Lambdas run the slow work from the same image: watchlist and portfolio checks, email scans, portfolio profiles, making things searchable, and the daily review of what's new about each user.
  Jimmy, the agent, is an ECS service of its own, also from that image (`api/agent/`).
- `gateway/`: the Lambda between API Gateway and the services. It starts a stopped service, answers 503 while it starts,
  and tells services who is signed in, with their email if the request has an ID token and Cognito has verified it. It also
  tells the API when a WebSocket connection opens or closes.
- `../libs/jimmy-common/`: what every service shares: the app setup, idle shutdown, database (also through the Data API, for the
  Lambdas), key encryption, and the plug-ins (`plugins/`, one file each).

In `api/src/api/`, each folder holds everything about one topic, and `tests/` has the same folders:

| Folder | What's in it |
|---|---|
| `users/` | Who has an account. Cognito keeps their passwords. |
| `plugins/` | The plug-in requests, and what a user's saved keys give access to (`llm_access.py`) |
| `watchlist/` | The watchlist requests, and the check that names an idea (`idea_check.py`) |
| `research_papers/` | The paper requests, the files in S3 (`storage.py`), the check that a file is a research paper, which also finds its name (`paper_check.py`), finding papers the user already has (`duplicates.py`), keeping only quotes that are really in a paper (`quotes.py`), and the steps that add one (`intake.py`) |
| `watchlist_checks/` | Papers compared with ideas: the table (`checks.py`), the question for the model (`compare.py`), and the Lambda that runs these and the portfolio checks (`worker.py`) |
| `portfolio_checks/` | Papers judged against portfolios: the table (`checks.py`), and the question for the model (`interest.py`) |
| `email_accounts/` | The email account requests, Google's sign-in and Gmail (`google.py`), and when each account is scanned (`schedules.py`) |
| `email_scans/` | Research papers from email: the tables (`scans.py`), reading an email (`parse.py`), the links to open (`find_links.py`), opening them (`download.py`), emails kept for retries (`saved_emails.py`), and the Lambda (`worker.py`) |
| `portfolios/` | The portfolio requests, the uploads and statements (`reports.py` for the tables, `storage.py` for the files), what a model reads in one (`statement.py`), the arithmetic (`calculate.py`), the traits in each profile (`traits.py`), the models' answers (`answers.py`), what counts as evidence (`facts.py`), the steps as LangGraph graphs (`reading.py` for one statement, `workflow.py` for a profile, and `decisions.py` for one month's changes), the profiles in DynamoDB (`profiles.py`), and the Lambda (`worker.py`) |
| `notes/` | The note requests, the Word files in S3 (`storage.py`), the comments (`comments.py`), what the agent knows about the user (`background.py`), the edits they suggest (`edits.py`), the question for the model (`judge.py`), running it in the background (`agent.py`), and handing thoughts to Jimmy (`thoughts.py`) |
| `search/` | Jimmy's search: what a feature hands over (`passages.py`), the tables (`items.py`), the search itself (`search.py`), and the Lambda (`worker.py`). Each feature's `searchable.py` says what Jimmy can use from it (`feature.py`), and `features.py` lists them. |
| `chats/` | The chat requests, the chats and their questions (`chats.py`), and handing a question over to the agent (`requests.py`) |
| `agent/` | Jimmy: its service (`main.py`), taking questions off the queue (`worker.py`), answering one (`answer.py`), showing the answer while it's written (`live.py`), and its tools (`tools.py`) |
| `learning/` | What Jimmy knows about each user (`profile.py`), and the daily review that updates it: what's new (`news.py`), the review (`review.py`), and its Lambda (`worker.py`) |
| `prompts/` | The prompts: loading them from DynamoDB (`store.py`), the command that changes one (`publish.py`), and the first version of each (`first_versions/`) |
| `migrations/` | The tables |

`events.py`, `exchanges.py`, `kimi.py`, `pdf.py`, `sockets.py`, `sqs.py`, `titan.py`, `uploads.py`, and `workflow_models.py` are outside them because several folders use them.

| Request | What it does |
|---|---|
| `PUT /users/me` | Saves the signed-in user's ID and email. The website sends it each time it opens, with the ID token, which holds the email. |
| `GET /plugins` | Lists the plug-ins, with the last 4 characters of the user's key for the ones they've connected |
| `PUT /plugins/{id}/key` | Tests the key with the provider, then saves it encrypted. Also reconnects a removed plug-in. Answers 400 if the provider rejects the key, and 502 if it can't be tested; nothing is saved either way. |
| `GET /plugins/models` | Asks each LLM provider which models the user's saved keys can use right now. Also lists the providers that rejected their key, or couldn't be reached. |
| `DELETE /plugins/{id}/key` | Marks the user's row `INACTIVE` and erases the key |
| `GET /email-accounts` | Lists the user's email accounts, with when each was last scanned, and how its latest scan is going |
| `POST /email-accounts/sign-in-link` | Gives a link to Google's sign-in, which only asks to read email. It works for 15 minutes. |
| `POST /email-accounts` | Finishes the sign-in with the code Google sent back, and saves the account. Answers 400 if permission wasn't given or the link is too old, and 502 if Google can't be reached. |
| `DELETE /email-accounts/{id}` | Marks the account `INACTIVE`, erases its permission, and stops its scans |
| `PUT /email-accounts/scan-frequency` | Sets how often all of the user's Gmail accounts are scanned |
| `POST /email-accounts/scan` | Scans all of the user's email accounts now. Answers 409 if there's no account, no LLM key, or the sign-in expired. |
| `GET /watchlist` | Lists the user's ideas, newest first |
| `POST /watchlist` | Checks the idea and names it (at most 20 characters), then saves it. Answers 400 with a reason if it isn't a research idea, 409 if the user has no LLM key, and 502 if the idea can't be checked; nothing is saved in any of those cases. |
| `DELETE /watchlist/{id}` | Marks the idea `INACTIVE`, and its checks `WATCHLIST_DELETED` |
| `POST /research-papers/upload-link` | Gives the browser a link that sends one PDF (up to 25 MB) straight to S3. It works for 10 minutes. |
| `POST /research-papers` | Checks that the uploaded file is a research paper, then saves it with the name found in its text (`research_paper_name`). Answers 400 with a reason if it isn't one or can't be read, 404 if nothing was uploaded, 409 if the user already has it, and 502 if it can't be checked; nothing is saved in any of those cases. |
| `GET /research-papers` | Lists the user's papers, newest first, each with the ideas it matches by at least 50%, and the portfolios it scores at least 70 for, with the scores |
| `GET /research-papers/{id}/checks` | How well the paper fits each portfolio and matches each idea, best first |
| `GET /research-papers/{id}/source` | A link that shows the PDF, and a link to the email the paper came from, in Gmail, or one that downloads the PDF if the user uploaded it. The PDF links work for an hour. |
| `GET /portfolios` | Lists the user's portfolios, each with the latest month it has a statement for |
| `POST /portfolios` | Makes a portfolio with a name (up to 60 characters). Answers 409 if the user already has one with that name. |
| `GET /portfolios/{id}` | The latest profile, every month's decisions, and the statements, with a link to each PDF that works for an hour |
| `POST /portfolios/{id}/reports/upload-link` | Gives the browser a link that sends one PDF straight to S3, like the one for papers. Answers 409 if the user has no Anthropic or OpenAI key. |
| `POST /portfolios/{id}/uploads` | Saves up to 24 uploaded statements as one upload, and puts them on the queue to be read. Returns the ones it left out, with the reason: the PDF can't be read, or the portfolio already has it. |
| `GET /notes` | Lists the user's notes, last changed first |
| `POST /notes` | Makes an empty note with a name |
| `GET /notes/{id}` | The note's open comments, including the ones Jimmy is still answering, and a link that fetches its Word file, for 10 minutes |
| `PUT /notes/{id}` | Renames it |
| `POST /notes/{id}/save-link` | Gives the browser a link that replaces the Word file (up to 25 MB) in S3 |
| `POST /notes/{id}/saved` | Marks the note as saved, once S3 has the file |
| `POST /notes/{id}/read` | Has the agent judge the new paragraphs, in the background |
| `PUT /notes/{id}/comments/{id}` | Marks a comment `ACCEPTED` or `DISMISSED` |
| `GET /chats` | Lists the user's chats with Jimmy, last used first, without the ones for questions in notes, and starts the agent if it's stopped |
| `POST /chats` | Starts a chat with a question. Answers 409 if the user has no Anthropic or OpenAI key. |
| `GET /chats/{id}` | The chat's questions, each with its status, answer, and sources, or why there's no answer |
| `POST /chats/{id}/questions` | Asks another question in the chat, with the same 409 |
| `DELETE /chats/{id}` | Hides the chat from the user and from Jimmy. It stays saved. |
| `GET /user-profile/findings` | Lists what Jimmy knows about the user, surest first, with how many of each thing it was seen in |
| `DELETE /user-profile/findings/{id}` | Removes one, and keeps it from being learned again from the same evidence |
| `POST /events` | Saves that the user opened a paper, a paper's source, a portfolio's profile, or a note |
| `POST /notes/socket-pass` | Gives a pass that opens one WebSocket connection, within a minute |

The test is a free request that only reads (`key_check` in each plug-in's file). It shows that a key works, not that the account has
credit left.

**Finnhub and Bigdata.com** have lookups that Jimmy can choose to make: a company's SEC filings, financial statements, and earnings, and
searching the news. They are in `TOOLS` in each plug-in's file, with their descriptions and parameters for the model (`plugins/tools.py`).

**Jimmy** (`agent/`) answers questions with Claude Opus 5.6, or GPT-6.2 Sol without an Anthropic key, on the user's key. The API saves a
question as a `PENDING` exchange, puts it on an SQS queue, and starts the agent's service if it's stopped. The queue keeps each chat's
questions in order, and the agent works on up to 10 at once. The model picks its tools: search, opening a whole item, what it knows about the user, each feature's
lookups, and those of the plug-ins the user connected. It can use several at once, for up to 3 rounds, and then has to answer.
With each question it gets its introduction, what each feature holds, a few facts about the user, and the chat's last 10 questions and
answers. Sources whose quote isn't really in what the tools gave are dropped. While the model works, open
pages get its steps and its answer so far over the WebSocket, about 7 times a second (`live.py`), and are told when the answer is ready.
A step is a short line: what the model is thinking about, which comes from the provider, or the tool it's using (`doing` in each `Tool`). The steps, and how long they took, are saved with the answer.
Claude's lines are thinking titles, a beta feature, and OpenAI's are the titles in its thinking summaries. If the provider refuses to give them, Jimmy answers without them.
If the agent is cut off, the question is tried again, up to 3 times. If the model can't be used, the user is told why instead.

**Kimi K3** on Bedrock checks and names ideas, checks that uploads are research papers, and finds their names. The code is in `idea_check.py`
and `paper_check.py`. That goes on Jimmy's AWS bill, not the user's key.

**The notes agent** runs on Claude Haiku 5.5, or GPT-6 Luna without an Anthropic key, on the user's key, each time they pause. It gets the note, the newest profile of
each portfolio, the watchlist, and the names of the newest 100 papers. It never comments itself. It picks the thoughts that are finished and could use a response, such as
questions, requests, and likely mistakes, which is usually none, and hands them to Jimmy (`notes/thoughts.py`), with the note's paragraphs around them. Paragraphs have no lasting ID in a Word file, so
comments are kept with their paragraph's text, and the words in it they're about. A paragraph can have several.

Each thought is saved as an empty comment, and Jimmy fills it in: up to 60 words, with a passage to add to the note, or edits to what's there, if those help. He gets the
`respond_in_note` prompt on top of the usual introduction. He can also say nothing. Then the comment is marked `QUIET`, he isn't asked about the same words again, and the
exchange isn't part of the chat, searches, or learning. A note's thoughts are in a chat of its own, with a `note_id`, which Jimmy can search but isn't in the list of chats. Writing more in the
same paragraph doesn't ask again, and a thought that was dismissed or taken out before Jimmy got to it gets no response.

**Events** (`events.py`) are what users do, saved so that Jimmy can learn about them: adding or removing an idea; uploading or
opening a paper, or opening its source; creating a portfolio, uploading statements, or opening a profile; and creating, opening, or
renaming a note, or accepting or dismissing a comment. A request that changes something saves its own event, and the website reports what
is opened. A new feature should call `events.save` for the actions that say something about the user.

**Exchanges** (`exchanges.py`) are what the AI is asked and what it answers, for the same reason. `ResearchModel.ask` and `kimi.ask` save
each one: a file in S3 with everything, and a short record in the `exchanges` table. They have to be given an `Exchange`, which names the feature
and its prompts. A PDF is saved as its place in S3. Emails, files that may be refused, positions, and trades are left out, because
they aren't kept anywhere else either, and API keys are never part of it. When the user accepts or dismisses a comment, that is added to
its exchange as the `outcome`. If an exchange can't be saved, the feature carries on. Jimmy only learns from the ones that are questions to it.
Questions to Jimmy are exchanges too, with a `chat_id`. What the tools gave is in a second file, which `steps_key` names.

**Learning** (`learning/`) is how Jimmy gets to know each user. Once a day, a schedule starts a Lambda, which reviews each user with something new:
what they did (events), what they asked Jimmy, and new passages marked `about_user`, from any feature. It leaves out deleted chats and
the background AI calls, and the last 15 minutes wait for the next day, so that questions have their answers. Claude Opus 5.6, or GPT-6.2 Sol without
an Anthropic key, compares it with what Jimmy knows, on the user's key, and says which findings to add, strengthen, weaken, or drop. Code
only makes the changes that point to something real, and works out how sure each finding is: evidence counts half as much after 180 days,
everything from one note counts once, and something seen once is never more than `LOW`. So findings fade if nothing new supports them.
They are in DynamoDB, one item for each user (`profile.py`). The user can see them and remove them, and a removed one isn't learned again from the same evidence.
Jimmy reads them with its `get_user_profile` tool. If a review fails, the next day's starts from the same place. The same Lambda
also sends any work that never got onto its queue. A new feature is learned from if it saves events, or marks its passages.

**Search** is for Jimmy. Each paper, note, watchlist idea, portfolio, and chat is a row in `items`, split into passages of up
to 1,200 characters, usually a paragraph or two, in `passages`. Each passage has a vector from Titan, says whose words it is, and
whether Jimmy can learn about the user from it. A feature calls `items.save` in the same transaction as a change, and then `send_waiting`,
which puts the item on a queue. A Lambda asks the feature for the text, and only makes vectors for passages that changed. Notes wait 30
seconds, so the saves until then share one run. If an item changes during its run, it gets another. A run is tried 3 times. `search`
combines the closest passages by meaning and by exact words, drops near-copies, and returns up to 10, newest first. Jimmy can limit each search to some
types of items, such as only notes and chats, and run several searches at once. If a question is unclear, it's told to search past chats. What was saved before search
existed can be found once it changes. Jimmy calls a paper by the name in the paper itself, or its file name if it has none, and can look it up by either.

To give Jimmy a new feature, add its type to `items.py`, a `searchable.py` with a `FEATURE`, listed in `search/features.py`, and a prompt that
says what it holds.

**WebSockets** (`sockets.py`) only carry messages to the browser. API Gateway holds the connections, and the gateway Lambda passes each new
one on to the API with its pass, since API Gateway can't check Cognito logins on a WebSocket. A page that misses a message catches up when it reconnects, and each message about an unfinished answer has all of its text so far.

**Watchlist checks** compare each paper with each idea, using the user's own model (Claude Sonnet 5.6, or GPT-6.2 Sol without an Anthropic key). Adding a paper or an idea adds
a `PENDING` row to `watchlist_check` for each pair and a message to an SQS queue, and a Lambda runs up to 5 at a time. If the queue
can't be reached, the messages are sent when the service next starts. The model gets the PDF itself, up to its first 100 pages,
so it sees charts and images as well as the text. With Claude, that takes up to about twice as many
tokens as the text alone. Quotes that aren't really in the paper's text are dropped, so what a chart shows goes in the explanation.
A check is tried 3 times if the provider is busy or down.

**Portfolio checks** ask whether a paper would interest the person behind a portfolio, given the beliefs, themes, style, and
approach in its newest profile. It doesn't have to mention anything they own, or agree with them. They use the same queue and Lambda
as the watchlist checks, and Claude Opus 5.5, or GPT-6.2 Sol without an Anthropic key. A new paper is checked against each portfolio
that has a profile, and a new profile is checked against the papers from the last 30 days, replacing their earlier results. Papers are
highlighted from a score of 70, and only if the model names a finding in the profile that they fit.

**Duplicate papers** are refused, whether uploaded or found in email. A paper is the same if its file is identical, or its words are,
leaving out lines that repeat on every page, such as "For J. Smith only". If not, Titan on Bedrock turns the text into a vector, and
papers at least 85% alike are compared by the user's own model. If that can't be done, the paper counts as new.

**Email scans** run on a schedule in EventBridge for each account, and when the user clicks Scan email. Each covers the time
since the last finished one, and 2 minutes before that in case an email arrived late. The first starts from when the user had
both an account and an Anthropic or OpenAI key, so older emails are never read. In each email, attached PDFs are taken as they
are, and the user's model (Claude Opus 5.5, or GPT-6.2 Sol without an Anthropic key) picks which links lead to research papers.
Links to a login or a web page are skipped, and links to a site that's down are tried once a day for 3 days. Emails are kept in
S3 only until the scan finishes, and for a day at most.

**Portfolio profiles** are written once for each upload, when all of its statements have been read, by the user's own model (Claude Opus 5.5, or GPT-6.2 Sol without an
Anthropic key). A model copies out the positions and trades, and code checks that they add up, calculates the numbers, and finds
the meaningful changes. Then a model works out the likely reasons and writes the profile. With a Bigdata.com key, it can search the
news up to 3 times for each month, only for meaningful changes. Without one, it carries on without news. Positions and trades
are deleted once the profile is written. Statements are read side by side, but a portfolio's profiles are written one at a time,
because each builds on the ones before. If a try stops after saving the profile, the next one keeps it instead of writing
another. The model first checks that each file is a monthly report. Anything else, such as a
yearly statement, is skipped, and so is a file that can't be read.

Anthropic lists only LLMs, with names. OpenAI lists every kind of model with no type, so `openai.py` picks the LLMs by their id and
leaves out dated copies, and models from before GPT-4o, which can't answer in the format the checks need. If OpenAI starts naming models differently, update the patterns there.

**Background jobs** must run inside `with idle.busy():`, or the service can shut down in the middle of one.

**To change a table**, add the next numbered file in `api/src/api/migrations/`. Each deploy runs the
new ones in a Lambda (`migrate.py`) before anything moves to the new version, and stops there if one fails. The service also runs them
when it starts, which is how it happens locally. The old version keeps running for a moment on the new tables, so don't remove
anything it still uses. Files are split into statements at each semicolon, so functions written with `$$` won't work. Never edit a file
that has been deployed.

**To change a prompt**, publish a new version. The newest one is always live, within a minute, and without a deploy. This saves the
live version of `explain_portfolio_decision` to a file:

```bash
AWS_PROFILE=siby_baskt AWS_DEFAULT_REGION=us-east-1 .venv/bin/python -m api.prompts.publish dev2 explain_portfolio_decision > explain_portfolio_decision.md
```

Once you've edited it, this publishes it:

```bash
AWS_PROFILE=siby_baskt AWS_DEFAULT_REGION=us-east-1 .venv/bin/python -m api.prompts.publish dev2 explain_portfolio_decision explain_portfolio_decision.md --note "What changed, and why"
```

The prompts are listed in `store.py`, with the placeholders, such as `{max_quotes}`, that each one must have. Versions never change, so
to go back to an old one, publish its text again. The format of an answer is in the code, so a prompt that needs a new field needs a
deploy too. Each idea, paper, check, statement, and profile is saved with the versions of the prompts behind it, in `prompt_versions`.
Older ones don't have it.

**To add a prompt**, list it in `store.py`, and add its text to `first_versions/`. The next deploy adds it to the table as version 1.
Changing that file later does nothing where it has been deployed.

**To switch a model**, change it in the `workflow_models` table. It has the model for each workflow and provider, and the provider that goes
first for users with keys for both. The next call uses the new one, without a deploy. The models named in this file are the ones each workflow started with. This shows them all:

```bash
AWS_PROFILE=siby_baskt AWS_DEFAULT_REGION=us-east-1 .venv/bin/python -m api.workflow_models dev2
```

This switches one, and `--first` also makes its provider go first:

```bash
AWS_PROFILE=siby_baskt AWS_DEFAULT_REGION=us-east-1 .venv/bin/python -m api.workflow_models dev2 PORTFOLIO_CHECKS anthropic claude-opus-5-6
```

It checks that the model belongs to the provider, but not that it exists, so check its name first. A Bedrock model other than Kimi K3 also needs
a permission in `infra/stacks/api/main.tf`. Each exchange is saved with the model it used, to compare before and after. A new
workflow needs a name in `workflow_models.py`, and its rows in a migration.

**To add a plug-in:**

1. Add its file to `plugins/` in `jimmy-common`, and list it in `PLUGINS` there. An LLM provider also needs `read_models`, `has_model`, `ask`, and `ask_with_tools`. One with lookups for a model needs `TOOLS`.
2. Add its row to the `plugins` table with a new migration.
3. Add its logo to `web/public/logos/`.

## Run and test on your computer

No Docker needed, and AWS only for adding an idea or a paper, which asks the real Kimi K3 and Titan. From the repo root:

```bash
python3.14 -m venv .venv && .venv/bin/pip install -e libs/jimmy-common -e 'services/api[dev,local]'
```

This runs the API. `local.py` isn't in the repo, so get a copy from someone who has it:

```bash
AWS_PROFILE=siby_baskt .venv/bin/python services/api/local.py
```

It runs the queues' work and the agent too, but not the schedules. To connect Gmail, also set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`.

These run the tests:

```bash
.venv/bin/pytest services/api
```

```bash
.venv/bin/pytest services/gateway
```
