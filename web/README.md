# web

Jimmy's frontend: React and TypeScript, built with Vite. Users sign in with email and password
(Cognito user pool `jimmy-dev2-users`), then see a blank landing page (`/`), a Watchlist page (`/watchlist`), and a Plug-ins page (`/plug-ins`),
with the nav bar on the left. Plug-ins is a grid of company logos; clicking one
opens a window to add or replace that company's API key, or remove the plug-in. The list comes from the API, and only the
last 4 characters of a saved key ever come back. While the backend starts up, the page waits and tries again. No sign-up,
password reset, or sign-out yet.

Watchlist lists the ideas a user wants to watch for in research. When the page opens, it asks the API which LLMs the user's keys
can use, and those fill the dropdown for a new idea. The rest of the page doesn't wait for them, but the Add button does. With no
LLM keys, the button says "Add LLM keys", or "Saved Keys are Invalid" if none of them work, and leads to Plug-ins. The API checks
and names each new idea: if it's refused, the reason shows under it, and if not, its name writes itself out on the page.

To run it, start the API first (see [services/README.md](../services/README.md)). Locally, everyone who signs in is the
same user.

```bash
npm install
npm run dev
```
