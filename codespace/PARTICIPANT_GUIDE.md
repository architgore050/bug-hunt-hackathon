# Optional coding-agent Codespace (Fall Back, Level 3)

- Project: Bug Hunt CTF platform (Fall Back event, Software Development Club, VIT Bhopal University)
- Status: optional participant path for Level 3 repair work; the default event mode stays manual coding
- Audience: participants who want to use an AI coding agent with their own account

This guide is for the OPTIONAL coding-agent GitHub Codespace. It is one of two
ways to work the Level 3 repair tickets; the other is editing the app on your
own laptop. Using the agent is never required, and the event does not provide,
issue, store, or see any AI account, token, or key. You bring your own account
and sign in yourself.

**Network requirement.** A Codespace and the agent sign-in need internet
access to GitHub and to OpenAI or Google. The event preset is offline with an
isolated venue network, so this path only works if your organizers have
explicitly enabled the optional networked agent path for Level 3. If they have
not, use the local fallback below (prepared before the event, since the venue
network will not let you install dependencies on the day).

## What this Codespace gives you

- A ready-to-use browser VS Code workspace with the Marina challenge app and its
  dependencies already installed. The same workspace can also be provided as a
  local container on the organizer's host; the sign-in and run steps below are
  identical either way.
- Two coding agents installed globally, launched by command: the OpenAI Codex
  CLI (`codex`, first-run flow "Sign in with ChatGPT") and the open-source
  Gemini CLI (`gemini`, first-run flow "Sign in with Google"). Aider is not
  part of this workspace.
- The app ready to start on a forwarded port (4172 Option A, 4174 Option B;
  the optional split frontend server and nginx front are 4173 and 4175)
  with its dependencies already installed, so you can reproduce a failure,
  apply a fix with the agent, and verify it, all in the same workspace.

Nothing secret is baked into the workspace. Your agent credentials are created
inside it at sign-in time, stored under `$CODEX_HOME` for Codex and `~/.gemini`
for Gemini CLI (not in the repository), and are never part of any file you
submit. The event never issues, stores, or sees them; they belong to your own
ChatGPT or Google account.

## Before you start

1. A GitHub account. A free account is enough to open a Codespace within the
   monthly free core-hour allowance. Check your remaining allowance at
   https://github.com/settings/billing before the event; if it is exhausted,
   use the local VS Code fallback in "If you cannot use a Codespace".
2. An account for at least one agent: a ChatGPT account at
   https://chatgpt.com for Codex, or a Google account at
   https://accounts.google.com for Gemini CLI. Sign-in is OAuth against your
   own account; no token is provided by the event. Free-tier availability and
   limits are set by OpenAI and Google and can change (check their current
   documentation); a paid plan only raises limits. If neither agent is
   available on your account on the day, use the local fallback.
3. The repository for your team's locked option (A or B), opened in Codespaces
   from the "Code" menu on the repository page, or from the launch link your
   organizers share.

## Open the Codespace

1. Open your team's challenge repository on GitHub.
2. Choose Code, then the Codespaces tab, then Create codespace. The first build
   takes a few minutes while the image installs the app dependencies and both
   CLIs.
3. When the browser VS Code opens, the post-create step has already installed
   dependencies and printed the next steps. The forwarded ports 4172 (Option A)
   and 4174 (Option B), plus 4173/4175 for the optional front ends, appear in
   the Ports panel.

## If you are in a local container (organizer-hosted)

Some events host each student's workspace as a container on the organizer's
laptop instead of a Codespace. The agent and sign-in steps below are the same;
only the access details differ.

- Your organizer gives you your own app URL, `http://<organizer-lan-ip>:<port>`.
  The port is yours alone, so several students can run the app at once. Open
  that URL in YOUR browser.
- Start the app inside your container with `bash start-app.sh` (it listens on
  every interface so your mapped port reaches it).
- The agent runs in a durable session. Re-attach with `tmux attach -t agent`;
  open another terminal with `tmux new-window -t agent`. Closing your terminal
  does not stop the agent, and after a container restart it resumes your last
  chat from your own volume without asking you to sign in again.

## Sign in with your own account

Each agent needs to be authenticated once per workspace, with YOUR OWN account.
Both flows print a URL. Always open it on your own laptop or phone, never on the
organizer's machine.

### Codex (ChatGPT account)

In a Codespace the device-code flow is the reliable path because it does not
depend on a localhost redirect.

1. Open a terminal (Terminal, New Terminal).
2. Run:

   ```bash
   codex login --device-auth
   ```

3. A URL and a short code appear in the terminal. Open the URL in your browser,
   sign in with your own ChatGPT account, and enter the code.
4. Confirm with `codex login status`.

This is OAuth: you authorize the Codex CLI against your own ChatGPT account; the
CLI stores the resulting credential locally under `$CODEX_HOME`, never in this
repository. Device-code sign-in must be enabled in your ChatGPT security settings
(or, for a workspace account, your admin's workspace permissions); if it is not
available, use the browser-redirect flow below or the local fallback.

If you prefer the browser-redirect flow, run `codex login`, forward port 1455 in
the Ports panel, and complete the sign-in; the CLI listens on port 1455
(`/auth/callback`) inside the workspace. The callback reaches it reliably in VS
Code Desktop with Codespaces port forwarding; in a browser-only Codespace the
device-code flow above is the dependable path. This flow is runtime-unverified
here. To sign out and remove the stored credential, run `codex logout`.

### Gemini CLI (Google account)

1. Run:

   ```bash
   gemini
   ```

2. Choose "Sign in with Google" on the first screen (the other choices are a
   Gemini API key or Vertex AI, which the event does not provide).
3. The CLI prints a Google OAuth URL and asks for an authorization code. Open
   the URL on your own device, approve it, and paste the code back.
4. The credential is stored under `~/.gemini`, never in this repository.

Gemini CLI also needs the workspace folder trusted on first run; choose "Trust
folder" for this repository only. Free-tier availability and quota are set by
Google and can change; check Google's current Gemini CLI documentation.

The event never receives your token. Do not paste your token, password, or
recovery codes anywhere in the repository, a report, or a message to organizers,
and do not commit anything under `$CODEX_HOME` or `~/.gemini`.

## Run the agent on the challenge

1. Start from the Level 3 prompt template so every team's first move is the
   same (the template is in the Level 3 workspace brief your team receives when
   it enters the Level 3 workspace).
2. Run the agent you signed in with, from the repository root:

   ```bash
   codex     # Codex
   gemini    # Gemini CLI
   ```

3. Paste the ticket text under the template, keep the constraints verbatim, and
   let the agent reproduce the failure before it changes anything.
4. Review every change yourself. The agent's output is a draft; you own your
   submission.

## Reproduce and verify

Run the app and its checks in the same Codespace:

- Option A (Node/Express):

  ```bash
  npm start          # http://localhost:4172
  npm test           # the shipped suite
  ```

- Option B (FastAPI + SQLite):

  ```bash
  .venv/bin/python main.py   # http://localhost:4174
  .venv/bin/pytest           # the shipped suite
  ```

Use the forwarded port URL in the Ports panel to open the app in your browser.
In a local container, use `bash start-app.sh` instead of the raw commands
below so the app listens on every interface and your mapped host port reaches
it.

## Rules for agent use (Level 3 only)

These follow the Level 3 brief's agent rules. Breaking any of them is a
competition violation.

1. Scope: the agent works only inside this repository folder. No plugin
   installs and no new dependencies beyond what the app already lists.
2. Scope of knowledge: never point the agent at platform storage, other teams'
   work, or anything outside this workspace.
3. Logging: keep every agent command and its output in the workspace log
   (`AGENT_LOG.txt` in this repository root; the platform brief names
   `agent/AGENT_LOG.txt`, but this workspace does not ship an `agent/`
   directory). Organizers may ask to see it.
4. Human verification: the agent's output is a draft. A human reviews every
   change before it is accepted.
5. Reproduce first: a fix is accepted only with the failing check it turns
   green.
6. No new defects: after each accepted change the suite must have no fewer
   failures than before, and the fixed flow must work end to end.

Network access is the one rule this workspace cannot mirror: the coding agent
and its sign-in talk to OpenAI, which the Level 3 brief's agent rules otherwise
forbid. Use this Codespace only when organizers have announced the agent-path
amendment that permits it; the brief itself says that amendment is an
organizer decision. Levels 1 and 2 stay no-AI either way.

## If you cannot use a Codespace

Use the local fallback: clone the repository, install Node 22.13 or newer (and
Python 3.12 plus nginx for Option B), and run the app on your own machine with
the same commands above. If the venue network is isolated, install these
dependencies before the event. The challenge and the rules are identical; only
the editor differs. A participant without an unused Codespace allowance, or on
an unsupported browser, is not disadvantaged in score.

## Known limits and honest caveats

- Free agent usage limits (ChatGPT for Codex, Google for Gemini CLI) vary by
  plan and can change; if you hit a limit the agent pauses until it resets.
  Plan the session so the agent is not on the critical path for every ticket.
- Codespaces free core-hours are limited per month. Stop the Codespace when you
  are not using it to conserve hours.
- The Codespace is a convenience, not a monitored exam terminal. The event's
  fairness controls (network isolation on the day, the honor clause, and human
  review) still apply. Do not use the Codespace to reach outside the challenge.
- Both CLIs (`codex`, `gemini`) are installed and their sign-in URLs print
  without opening a browser; a real signed-in session is still unverified here.
  Gemini CLI is pinned in the image, the Codex CLI version is whatever npm
  resolves, and both vendors' plan limits can change. Check `codex --version`,
  `gemini --version` and the vendor help pages for your plan on the day.