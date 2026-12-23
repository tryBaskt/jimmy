# Portfolio profile: prompts

A user uploads one or more monthly statements together, and Jimmy writes one
new profile of how they invest once all of them have been read.

## Which step does what

| Step | Done by | Bigdata.com |
|---|---|---|
| 1. Check that the PDF is a monthly report, and read it. Anything else is skipped | **Prompt 1** | |
| 2. Check that it adds up. If not, read it again once | Code, then **prompt 2** | |
| 3. Describe holdings that aren't in the last profile | **Prompt 3** | |
| 4. Calculate the numbers, and pick the meaningful changes | Code | |
| 5. Group the changes into decisions, and plan the searches | **Prompt 4** | |
| 6. Search | Code | At most 3 searches a month |
| 7. Explain each decision | **Prompt 5** | At most 1 more search each, within the 3 |
| 8. Write the next profile | **Prompt 6** | |
| 9. Check that every claim points to something real, and save the profile | Code | |

Steps 1 and 2 run for each statement, side by side. The rest run once for the upload, when every statement has been read. A statement
that fails is left out, and if they all fail, there's no new profile. Steps 5 to 7 run for each month at the same time, and are
skipped for a month without meaningful changes.

**Meaningful** means the user traded it, and either:
- it's a new position or a full exit of at least 2% of the portfolio, or
- the trading moved its weight by at least 2 points, not counting its share of any money added or taken out.

Price moves, reinvested dividends, and regular deposits spread over everything don't count.

One statement is enough to find these. It lists the closing positions and the month's trades, so code works out what was held at
the start.

## What is saved

Positions and trades are kept in S3 until the profile is written, and then deleted. What stays is the PDF in S3, and:

| Table | Where | What it holds |
|---|---|---|
| `portfolios` | Postgres (RDS) | One row for each portfolio, with the name the user gave it |
| `portfolio_uploads` | Postgres (RDS) | The statements a user uploaded together, and whether their profile has been written |
| `portfolio_reports` | Postgres (RDS) | Each uploaded file, the upload it was part of, and whether it's been read |
| `jimmy-dev2-portfolio-profiles` | DynamoDB | A new profile after each upload. Old ones never change. |

The user uploads each statement to a portfolio they've named. If a PDF covers more than one account, each is checked on its own, and
together they count as that portfolio. So do two statements for the same month in one upload.

Anything with a strict format goes in Postgres. A profile is mostly written by a model, so it's one document in DynamoDB. It holds the
summary, the traits, the holdings with their weights, and the main numbers and decisions of each month in the upload.

**Every profile has the same format**, with the same 24 traits in the same order, so that a model can read earlier profiles and
compare them. A trait with nothing to say is still there, with the status `NEEDS_MORE` or `NOT_AVAILABLE`.

**`prompt_versions`** says which version of each prompt a profile came from, such as `{"group_changes_into_decisions": 2, "explain_portfolio_decision": 1}`. The versions of the
prompts that read a statement are saved with the statement. The model that wrote the profile is saved too. Older profiles have
`prompt_version` instead, one number for the whole set. Prompts can change, but the format shouldn't: if it has to,
earlier profiles need converting. `profiles.py` does that for `prompt_version` 1, which wrote one profile for each statement.

## Rules for every prompt

- **Code does the arithmetic.** Prompts 4 to 6 get finished numbers, and are told not to work out their own.
- **Every claim has an id.** For each run, code gives every position, trade, number, and source an id such as `T14`. Claims cite ids,
  and code drops claims whose ids don't exist. It then saves each one as short text with its month and page, such as "Gold fund, 12% of the portfolio" from page 2 of October.
- **"Unknown" is a good answer.** There's no commentary, so a reason is always inferred, never stated by the user.
- **Private details stay out of Bigdata.com.** Searches are about the market. They never mention the user, their account, or their amounts.
- **The format is enforced by a JSON schema**, as in the watchlist checks, so the prompts describe what each field means and not how to write JSON.
- They're written to work with both Claude and GPT models, on the user's own key.

## The prompts

Their full text is in DynamoDB, in `jimmy-dev2-prompts`, under the names below. [services/README.md](../services/README.md) says how to
read or change one.

| Prompt | Gets | Returns |
|---|---|---|
| 1. Read the statement (`read_monthly_statement`) | The PDF | Whether it's a monthly report, and if so, for each account: the period, the opening and closing value, the cash, the positions, and the activity |
| 2. Read it again (`reread_monthly_statement`) | The PDF, the first answer, and what doesn't add up | The same as prompt 1 |
| 3. Describe holdings (`describe_new_holdings`) | Symbols and names | What each one is, its asset class, regions, sectors, company size, styles, currency, and what moves its price |
| 4. Group the changes (`group_changes_into_decisions`) | The month's meaningful changes, and how many searches are left | Decisions, each with a title, its changes, and a search if one is worth it. Code sets the dates: from 14 days before the first trade to the day of the last one. |
| 5. Explain one decision (`explain_portfolio_decision`) | Its trades, the month's numbers, earlier decisions and changes in the same securities, and the news | Up to 3 reasons with evidence and confidence, a summary, and one more search if it needs it |
| 6. Write the next profile (`write_portfolio_profile`) | The latest holdings, the numbers, trades, and decisions of each month in the upload, the last profile, and the numbers and decisions of the months added before | A summary and the 24 traits |

An empty string stands for anything missing, because the models' JSON schemas allow only a few fields to be null.

### The traits, and what these statements can show

| Trait | From these statements |
|---|---|
| Asset mix, regions, sectors, company size, currency, concentration | Shown |
| Turnover | Shown, by code |
| Trading behavior, performance drivers | Shown for one month, and across months from earlier profiles |
| Style, approach, themes, type of company favored, macro views, hidden bets, what they avoid | Inferred |
| Objective (instead of mandate), key beliefs | Inferred only, because there's no commentary |
| Holding period, style drift, changing views, risk, behavior under stress | Need several months |
| Catalysts | Only where a decision's likely reason was an event |

## Checking research papers

Each research paper is checked against each portfolio's newest profile, with one more prompt, `score_paper_to_portfolio`,
asked in [interest.py](../services/api/src/api/portfolio_checks/interest.py). It asks whether the paper would interest the person behind the
portfolio, given how they invest.

- **It gets** the PDF, the profile's summary, the findings that are shown or inferred, with their confidence, and the 15 largest
  holdings, only as examples.
- **It returns** the findings the paper fits, a short explanation, a score from 0 to 100, and up to 3 quotes.
- **The score** measures interest, not agreement. A paper that would suit almost any investor stays below 40.
- **Code checks the answer.** Quotes must be in the paper, and findings must be in the profile. Without a finding, the score is capped
  at 69, and papers are highlighted from 70.
- It never says what to buy, sell, or hold.
