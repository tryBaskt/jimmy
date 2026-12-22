# web

Jimmy's frontend: React and TypeScript, built with Vite. Users sign in with email and password
(Cognito user pool `jimmy-dev2-users`), then see a blank landing page (`/`) and a Plug-ins page (`/plug-ins`),
with the nav bar on the left. Plug-ins is a grid of company logos; clicking one
opens a window to add or replace that company's API key, or remove the plug-in. The list comes from the API, and only the
last 4 characters of a saved key ever come back. While the backend starts up, the page waits and tries again. No sign-up,
password reset, or sign-out yet.

To run it, start the API first (see [services/README.md](../services/README.md)). Locally, everyone who signs in is the
same user.

```bash
npm install
npm run dev
```
