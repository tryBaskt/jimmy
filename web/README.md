# web

Jimmy's frontend: React and TypeScript, built with Vite. Users create an account with their email and a password at
`/sign-up`, enter the code Cognito emails them, and are signed in (Cognito user pool `jimmy-dev2-users`; the pages are in
`src/account/`). Then they see a blank landing page (`/`), a Portfolios page (`/portfolios`), a Watchlist page (`/watchlist`), a Research papers page (`/research-papers`),
and a Plug-ins page (`/plug-ins`),
with the nav bar on the left, and Log out at the bottom of it. Plug-ins is a grid of company logos; clicking one
opens a window to add or replace that company's API key, or remove the plug-in. The list comes from the API, and only the
last 4 characters of a saved key ever come back. Gmail opens a window to connect accounts with Google's sign-in, choose
how often they're scanned for research papers, and remove them. While the backend starts up, the page waits and tries again. No password reset yet.

Watchlist lists the ideas a user wants to watch for in research. When the page opens, it asks the API which LLMs the user's keys
can use, and those fill the dropdown for a new idea. The rest of the page doesn't wait for them, but the Add button does. With no
LLM keys, the button says "Add LLM keys", or "Saved Keys are Invalid" if none of them work, and leads to Plug-ins. The API checks
and names each new idea: if it's refused, the reason shows under it, and if not, its name writes itself out on the page.

Research papers (`src/research-papers/`) is a grid of the papers a user has uploaded, each with the portfolios it fits, and the watchlist ideas it matches by at least 50%. Picking a PDF (up to 25 MB) sends it straight to S3, and then the API checks
that it's a research paper: if not, the page says why and nothing is saved. Clicking a paper opens a window (`ResearchPaperDetail`) that shows how well
it fits each portfolio and matches each watchlist idea, with quotes. At its top right is a link to the email the paper came from, or to download the PDF if it was uploaded. Users with a connected email account also have a Scan email button, which looks for new papers right away. While checks are running, the page asks for new results every 3 seconds.

Portfolios (`src/portfolios/`) is a grid of the user's portfolios. Clicking one opens its page (`/portfolios/<id>`), with three tabs: Profile
says how the user invests, with the evidence for each finding, Decisions explains each month's meaningful changes, and
Statements lists the PDFs and whether they've been read. Several statements can be uploaded at once, and lead to one new profile when all of them have been read. Until then,
the page asks for new results every 3 seconds.

To run it, start the API first (see [services/README.md](../services/README.md)). Locally, everyone who signs in is the
same user.

```bash
npm install
npm run dev
```
