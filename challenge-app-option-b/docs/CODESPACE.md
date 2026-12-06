# Optional coding-agent Codespace (Fall Back)

Status: participant-facing guide, aligned with the Level 3 agent rules in the
event brief. This workspace is optional. The event does not provide an account
or a token; you use your own Google account. Whether a coding agent may be used
for scoring is set by the event rules in force, see section 6.

This guide covers the optional browser workspace that pairs the Marina challenge
(FastAPI and SQLite variant) with the open-source Google Gemini CLI. It is one
of two supported ways to work on the code. The other is a plain local checkout
with Python 3.12, described at the end. Nothing you build or fix is uploaded
anywhere by this workspace; only your reports and, at Levels 3 and 4, your fix
artifact go to the competition platform. The coding agent itself is a separate
service: anything you send to it is processed by Google under your own account,
see section 8.

## 1. What you need

- A GitHub account, and access to the challenge repository. Codespaces on your
  own personal repositories have a free monthly allowance; organization-owned
  repositories depend on the organization's own Codespaces billing. GitHub
  states a personal free plan includes a monthly core-hour allowance plus
  storage and blocks further use once it is spent unless a payment method is
  added; exact figures are set by GitHub, change, and are re-checked at
  https://github.com/settings/billing. This event does not provide or top up
  that allowance. (Figures above are as published by GitHub; treat them as
  unverified for event day and check your own billing page.)
- A Google account for the coding agent. No account, key, or token is provided
  by the event. Whether a free individual allowance for the Gemini CLI exists
  for your account, and its size, is set by Google's current terms and is NOT
  guaranteed here; Google's own pages have given different answers, so re-check
  at https://geminicli.com before relying on it (see section 7 and the
  troubleshooting note on sign-in). A school or Workspace account may ask for a
  Google Cloud project id at sign-in.
- A current Chromium-based browser or Firefox.
- Network access. The workspace needs the internet to build, to reach Google's
  model service, and to reach GitHub. The event being offline does not mean
  this optional workspace works offline; if your round prohibits networked
  tools, use the local checkout instead.

You do not need any token from the organizers. You do not need a paid plan for
this workspace to open; whether the coding agent can run a model for you is
between you and your Google account.

## 2. Open the Codespace

1. Open the challenge repository link shared by the organizers.
2. Press the green "Code" button, then the "Codespaces" tab, then "Create codespace".
3. Wait for the workspace to build. The first build installs the Python
   dependencies and the Gemini CLI, so it can take a few minutes. Later opens
   are faster.

When the terminal is ready it prints a short first-run checklist. The same steps
are below.

## 3. First run: sign in to the coding agent

1. In the terminal, from the repository root, start the agent:

   ```bash
   gemini
   ```

2. Choose "Sign in with Google" if that option is offered for your account, and
   finish the sign-in in the browser tab that opens. Which sign-in options
   appear depends on Google's current rules for your account type; the CLI
   shows what your account can use. The sign-in is stored in your home directory
   inside the Codespace, not in the repository, so nothing secret is committed.
3. When the agent prompt appears, you are ready. Type `/help` to see its
   commands, and `/quit` to leave.

The agent reads the repository as context. A project settings file
(`.gemini/settings.json`) turns off usage statistics and telemetry, so your
session does not report usage back to the vendor. Keep the agent working only
inside this repository; do not point it at anything outside it.

## 4. Run the app

Keep the agent session in one terminal and use a second terminal for the app:

```bash
python -m uvicorn main:app --host 0.0.0.0 --port 8081
```

Use the module form (`python -m uvicorn`). The app ships its own `http/`
package, and only the module form puts the repository root on `sys.path` so
that package wins over the standard library one; the bare `uvicorn` command
fails with `No module named 'http.middleware'`.

Then open the forwarded port 8081 from the "Ports" panel. FastAPI serves the
static frontend and the API on that port, so no separate nginx step is needed
for local work. The app stores its data in `data/marina.sqlite`, created on
first start. Set `MARINA_DB` to point at a different file if you want a clean
slate.

## 5. Work ticket by ticket

The Level 3 brief in the platform carries the repair set, the agent rules, the
prompt template and the handover draft. Start each session from that prompt so
every team begins the same way. The short version of the rules:

1. Reproduce the failure with the app's own checks or a direct HTTP call before
   changing anything.
2. Make the smallest correct fix in the right layer. Do not restructure the code
   or add dependencies.
3. Prove the fix: re-run the failing check, then run the full suite and show you
   broke nothing else.
4. Log every agent command and its output to `agent/AGENT_LOG.txt`, and review
   every change yourself before you accept it. You own your submission. The
   challenge tree's own agent rules in `agent/AGENT_RULES.md` apply; nothing in
   this workspace loosens them.

The app's checks are the source of truth for what "fixed" means:

```bash
pytest                                   # full suite
pytest test/integration/api/test_smoke.py  # the API smoke pass
```

## 6. If the agent is not for you

The Codespace is optional. Whether the coding agent may be used for scoring,
which levels it may be used at, and what must be logged are decided by the event
rules in force, not by this workspace. The current event baseline says AI tools
are prohibited for the main scored task and that AI services are unreachable
during the round; where it conflicts with the Level 3 agent rules in
`agent/AGENT_RULES.md`, the organizer's published decision controls. If the
rules for your round prohibit AI tools, do not use the agent; the workspace
still works as a normal editor and terminal. When in doubt, ask at the
organizers desk before you rely on it.

## 7. Quotas and what happens when they run out

- The Gemini CLI has a free allowance for some accounts, but the exact size,
  reset cadence, and which account types qualify are set by Google's current
  terms and can change. This event does not verify, provide, or top up any
  amount; check Google's live quota page for your own account. (Round figures
  such as a daily request cap seen in provider docs are unverified for event
  day.) When a limit is reached, the agent reports it; you can wait for the
  provider reset or continue by hand. Any limit here is a provider limit, not a
  competition rule.
- GitHub Codespaces free usage is monthly on personal accounts and stops when
  the quota is spent unless a payment method is added. If you run out, the
  Codespace stops and you fall back to the local checkout below.
- Neither limit is a competition rule. The event does not top either up.

## 8. Privacy and data

- The agent runs under your own Google account and its terms. Prompts and code
  you send are processed by Google under those terms, which differ by sign-in
  path. Do not assume code you send is private.
- Do not paste secrets, passwords, keys, event flag material, or anything from
  outside this repository into the agent.
- The project settings disable usage statistics and telemetry
  (`.gemini/settings.json`, plus `GEMINI_TELEMETRY_ENABLED=false` in the
  workspace). Review them yourself. Even so, content you send to the model goes
  to Google under your account terms; this setting only stops the CLI reporting
  usage statistics back.

## 9. Troubleshooting

- The sign-in tab does not open: run `gemini` again. If your account is a
  school or Workspace account, set `GOOGLE_CLOUD_PROJECT` to a project id you
  have access to, then retry.
- Sign-in is not offered or the model is refused: your Google account may not
  have a free Gemini CLI allowance (Google has moved some free tiers). Confirm
  against Google's current docs; the workspace still works as a plain editor,
  and the local checkout below always works. Ask your organizer before relying
  on a paid path; the event provides no token.
- Port 8081 does not open: check the "Ports" panel, forward 8081, and use the
  globe icon. Confirm uvicorn is still running in its terminal.
- The Codespace will not start: confirm you have free core hours left, then
  delete the Codespace and create a fresh one. If port or build steps fail,
  check `.devcontainer/` output in the build log.
- The agent is not allowed for your track: close it and work by hand. The app
  and the checks are unaffected.

## 10. Local fallback (no Codespace)

If you cannot use a Codespace, run the same app on your own machine:

```bash
# Python 3.12 or newer
pip install -r requirements.txt
python -m uvicorn main:app --host 0.0.0.0 --port 8081
# open http://localhost:8081
```

The repository, the checks and the reports flow are identical. Only the optional
agent workspace is missing. No Google account is needed for the app itself; only
for the optional agent.
