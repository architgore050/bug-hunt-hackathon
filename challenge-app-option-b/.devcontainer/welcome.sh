#!/usr/bin/env bash
# Printed in the terminal when the Codespace attaches. It points the student at
# the first-run steps without assuming any account or credential is present.
set -euo pipefail

cat <<'MSG'

=== Marina challenge Codespace (FastAPI variant) ===
This workspace is ready. Python, Node.js, the Google Gemini CLI and the app
dependencies are installed. No account or credential is baked in: you sign in
with your own Google account on first use.

First run
  1. Start the app:        uvicorn main:app --host 0.0.0.0 --port 8081
  2. Open the forwarded port 8081 (the "Ports" panel has a one-click link).
  3. Start the coding agent:  gemini
     Pick "Sign in with Google" and complete the browser sign-in. A personal
     Google account needs no extra setup. A school or Workspace account may ask
     for a Google Cloud project id first.
  4. Paste the Level 3 prompt template from your event brief, then work ticket
     by ticket. Review every change before you accept it.

Good to know
  - Work only inside this repository. No network installs beyond requirements.txt.
  - The full guide is in docs/CODESPACE.md.
  - If the agent hits a quota limit, wait for the reset or continue by hand.
  - Full manual (no agent) fallback: the same app runs locally with Python 3.12.

MSG