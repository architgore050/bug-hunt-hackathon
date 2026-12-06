#!/usr/bin/env bash
# Printed in the terminal when the Codespace attaches. It points the student at
# the first-run steps without assuming any account or credential is present.
set -euo pipefail

cat <<'MSG'

=== Marina challenge Codespace (FastAPI variant) ===
This workspace is ready. Python, Node.js, the open-source Google Gemini CLI and
the app dependencies are installed. Nothing secret is baked in: no account, key,
or event token is included, and you sign in with your own Google account on
first use. The app itself runs offline; the agent needs network access to
Google.

First run
  1. Start the app:        python -m uvicorn main:app --host 0.0.0.0 --port 8081
  2. Open the forwarded port 8081 (the "Ports" panel has a one-click link).
  3. Start the coding agent:  gemini
     If offered, pick "Sign in with Google" and complete the browser sign-in.
     Which options appear depends on Google's current rules for your account;
     the CLI shows what yours can use. Whether a free allowance exists for
     your account is set by Google, not by this event.
  4. Paste the Level 3 prompt template from your event brief, then work ticket
     by ticket. Review every change before you accept it; you own your
     submission. Check agent/AGENT_RULES.md first.

Good to know
  - This agent is optional. Whether it may be used for scoring is set by the
    event rules in force; currently AI tools are prohibited for the main scored
    task. When in doubt, ask at the organizers desk.
  - Work only inside this repository. Do not paste secrets or event flag
    material into the agent. App dependencies come only from requirements.txt.
  - The full guide is in docs/CODESPACE.md.
  - If the agent hits a provider quota limit, wait for the reset or continue
    by hand. Provider limits are not competition rules.
  - Full manual (no agent) fallback: the same app runs locally with Python 3.12.

MSG
