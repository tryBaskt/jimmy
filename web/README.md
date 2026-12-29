# web

Jimmy's frontend: React and TypeScript, built with Vite. Users create an account with their email and a password at
`/sign-up`, enter the code Cognito emails them, and are signed in (Cognito user pool `jimmy-dev2-users`; the pages are in
`src/account/`). Then they see Jimmy's page (`/`), which is the home page, a Portfolios page (`/portfolios`), a Watchlist page (`/watchlist`), a Research papers page (`/research-papers`), a Notes page (`/notes`),
and a Plug-ins page (`/plug-ins`),
with the nav bar at the top, and Log out at the right of it. Plug-ins is a list of companies; clicking one
opens a window to add or replace that company's API key, or remove the plug-in. The list comes from the API, and only the
last 4 characters of a saved key ever come back. Gmail opens a window to connect accounts with Google's sign-in, choose
how often they're scanned for research papers, and remove them. While the backend starts up, the page waits and tries again. No password reset yet.

The design is marked-up research: a white page on a grey-blue desk, with a red pencil for what matters. The pencil circles the page that's open, and a paper's scores of 70% or more
(`HIGH_SCORE` in `Checks.tsx`). Dates, scores, evidence, and sources go in the margin at the right, or below on narrow screens. All of the styles are in `src/index.css`, with the
colors at the top. Literata is for titles and reading, and Public Sans is for everything else. The logo, the circled j, and the favicon are `public/logo.svg`, `mark.svg`, and `favicon.svg`.

Jimmy (`src/jimmy/`) is where users ask Jimmy, the agent, about anything they have in the app. Their chats are listed on the left, last used first, and each has its own
address (`/chats/<id>`). A question shows right away, with one line under it that says what Jimmy is doing, such as "Searching your notes". The answer comes in as he writes it, and the line then says how long he took.
Pressing the line lists his steps. All of this comes over a WebSocket. The WebSocket also says when the answer is done, and the page looks every 15 seconds in case it missed that. It only connects while it's waiting. Next to an answer are its sources, and clicking one opens that paper,
note, idea, portfolio, chat, or news article. Answers are Markdown (`react-markdown`), without links or pictures, because text in a paper could trick the
model into writing one that sends the user's data somewhere. Opening the page also starts the agent, which takes about a minute if it was off.
What Jimmy knows (`/what-jimmy-knows`), from the button at the top, lists what it has learned about the user, where it was seen, and a Remove button for each.

On every other page, a round J (`FloatingJimmy.tsx`) floats over the page, and can be dragged anywhere on it. Clicking it opens a small chat, and clicking it again closes it. A list at the top picks one of the user's
chats, or a new one. It only shows Jimmy's latest message, not the questions or what came before. The J, the chat, and its place stay the same from page to page, until the app is reloaded. It and Jimmy's page both get their chat from `useChat.ts`.

Watchlist lists the ideas a user wants to watch for in research. When the page opens, it asks the API which LLMs the user's keys
can use, to see if any key works. The rest of the page doesn't wait for that, but the Add button does. With no
LLM keys, the button says "Add LLM keys", or "Saved Keys are Invalid" if none of them work, and leads to Plug-ins. The API checks
and names each new idea: if it's refused, the reason shows under it, and if not, its name writes itself out on the page.

Research papers (`src/research-papers/`) is a list of the papers a user has, by the name in the paper itself, or the file name for papers saved before names were. Each has the portfolios it fits, and the watchlist ideas it matches by at least 50%, with the percentages, in red under its name. Picking a PDF (up to 25 MB) sends it straight to S3, and then the API checks
that it's a research paper: if not, the page says why and nothing is saved. Clicking a paper opens its page (`/research-papers/<id>`, in `ResearchPaper.tsx`). On the left is how well
it fits each portfolio and matches each watchlist idea: pressing one shows why, with quotes, and closes the last one. On the right is the PDF, in the browser's own viewer. On narrow screens, the PDF goes below. At the top right is a link to the email the paper came from, or to download the PDF if it was uploaded. Users with a connected email account also have a Scan email button, which looks for new papers right away. While checks are running, the page asks for new results every 3 seconds.

Portfolios (`src/portfolios/`) is a list of the user's portfolios. Clicking one opens its page (`/portfolios/<id>`), with three tabs: Profile
says how the user invests, with the evidence for each finding, Decisions explains each month's meaningful changes, with bars for the weights before and after, and
Statements lists the PDFs and whether they've been read. Several statements can be uploaded at once, and lead to one new profile when all of them have been read. Until then,
the page asks for new results every 3 seconds.

Notes (`src/notes/`) is a list of the user's notes, which are real Word files. They can start a new one or import a .docx, and download it again.
A note (`Note.tsx`) opens in [docx-editor](https://github.com/eigenpal/docx-editor), which only loads then, because it's big. Its
packages are Apache 2.0, with open font licenses, except `@docx-editor.dev/pro`, `editor-api`, `docx-to-pdf`, and `telemetry`, which are paid, so
don't add those. Word's own comments and tracked changes need them: here they stay in the file, but aren't shown.

3 seconds after the user stops typing, the page saves the note's name if it changed, saves the file straight to S3, and sends the API the paragraphs that are new. While
the agent reads, a red dot pulses to the left of the page, next to each of those paragraphs in turn (`ReadingDot.tsx`). Jimmy's
comments show in red in the margin to the right of the page, level with the words they're about, which are highlighted (`Comments.tsx`). Pressing one goes to its paragraph, pressing a highlight makes its comment glow, and the x dismisses it. Accept makes the change they suggest (`edits.ts`), and nothing changes without it. A comment
shows a pulsing dot until Jimmy starts writing, then the text as he writes it, or why there's no answer. If he has nothing to say, it goes away. His steps aren't shown here. A comment also goes away when the
words it's about change. What was already in a note when it's opened isn't sent, and neither is what Jimmy wrote. Without an
Anthropic or OpenAI key, notes work, but the agent is off. A WebSocket says when the agent is done reading, and when Jimmy has responded. The page only connects when it's
waiting for some, so an open note doesn't keep the backend on.

To run it, start the API first (see [services/README.md](../services/README.md)). Locally, everyone who signs in is the
same user.

```bash
npm install
npm run dev
```
