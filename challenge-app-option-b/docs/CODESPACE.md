# Optional coding-agent Codespace (Fall Back)

Status: participant-facing guide, aligned with the Level 3 agent rules in the
event brief. This workspace is optional. The event does not provide an account
or a token; you use your own Google account.

This guide covers the optional browser workspace that pairs the Marina challenge
(FastAPI and SQLite variant) with the open-source Google Gemini CLI. It is one of
two supported ways to work on the code. The other is a plain local checkout with
Python 3.12, described at the end. Nothing you build or fix is uploaded
anywhere; only your reports and, at Levels 3 and 4, your fix artifact go to the
competition platform.

## 1. What you need

- A GitHub account. Codespaces are free for a monthly allowance of core hours
  on personal accounts. Check your remaining balance at
  https://github.com/settings/billing before the event.
- A Google account for the coding agent. A personal Google account is enough and
  needs no extra setup. A school or Workspace account may ask for a Google Cloud
  project id at sign-in.
- A current Chromium-based browser or Firefox.

You do not need a credit card, a paid plan, or any token from the organizers.

## 2. Open the Codespace

1. Open the challenge repository link shared by the organizers.
2. Press the green "Code" button, then the "Codespaces" tab, then "Create codespace".
3. Wait for the workspace to build. The first build installs the Python
   dependencies and the Gemini CLI, so it can take a few minutes. Later opens
   are faster.

When the terminal is ready it prints a short first-run checklist. The same steps
are below.

## 3. First run: sign in to the coding agent

1. In the terminal, start the agent:

   ```bash
   gemini
   ```

2. Choose "Sign in with Google" and finish the sign-in in the browser tab that
   opens. The sign-in is stored in your home directory inside the Codespace, not
   in the repository, so nothing secret is committed.
3. When the agent prompt appears, you are ready. Type `/help` to see its
   commands, and `/quit` to leave.

The agent reads the repository as context. A project settings file
(`.gemini/settings.json`) turns off usage statistics and telemetry, so your
session does not report usage back to the vendor.

## 4. Run the app

Keep the agent session in one terminal and use a second terminal for the app:

```bash
uvicorn main:app --host 0.0.0.0 --port 8081
```

Then open the forwarded port 8081 from the "Ports" panel. FastAPI serves the
static frontend and the API on that port, so no separate nginx step is needed for
local work. The app stores its data in `data/marina.sqlite`, created on first
start. Set `MARINA_DB` to point at a different file if you want a clean slate.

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
   every change yourself before you accept it. You own your submission.

The app's checks are the source of truth for what "fixed" means:

```bash
pytest                                   # unit suite plus integration suite
pytest test/integration/api/test_smoke.py  # the API smoke pass
```

## 6. If the agent is not for you

The Codespace is optional and the event rules in force decide whether the coding
agent may be used for your track. If the rules for your round prohibit AI tools,
do not use the agent; the workspace still works as a normal editor and terminal.
When in doubt, ask at the organizers desk before you rely on it.

## 7. Quotas and what happens when they run out

- The Gemini CLI free tier for a personal Google account is a daily request
  allowance. Heavy sessions can reach it. When you do, the agent reports the
  limit and resets later the same day.
- Codespaces free core hours are monthly. If you run out, the Codespace stops
  and you fall back to the local checkout below.
- Neither limit is a competition rule. They are provider limits, and the event
  does not top them up.

## 8. Privacy and data

- The agent runs under your own Google account and its terms. Prompts and code
  you send are processed by Google under those terms.
- Do not paste secrets, passwords, or anything from outside this repository into
  the agent.
- The project settings disable usage statistics and telemetry. You can review
  them in `.gemini/settings.json`.

## 9. Troubleshooting

- The sign-in tab does not open: run `gemini` again and pick "Sign in with
  Google". If your account is a school or Workspace account, set
  `GOOGLE_CLOUD_PROJECT` to a project id you have access to, then retry.
- Port 8081 does not open: check the "Ports" panel, forward 8081, and use the
  globe icon. Confirm uvicorn is still running in its terminal.
- The Codespace will not start: confirm you have free core hours left, then
  delete the Codespace and create a fresh one.
- The agent is not allowed for your track: close it and work by hand. The app
  and the checks are unaffected.

## 10. Local fallback (no Codespace)

If you cannot use a Codespace, run the same app on your own machine:

```bash
# Python 3.12 or newer
pip install -r requirements.txt
uvicorn main:app --port 8081
# open http://localhost:8081
```

The repository, the checks and the reports flow are identical. Only the optional
agent workspace is missing.