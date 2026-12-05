#!/usr/bin/env bash
# Printed in the terminal when the Codespace attaches. It points the student at
# the first-run steps without assuming any account or credential is present.
set -euo pipefail

cat <<'MSG'

=== Marina challenge Codespace ===
This workspace is ready. Node.js and the Google Gemini CLI are installed, and
the app dependencies have been fetched. No account or credential is baked in:
you sign in with your own Google account on first use.

First run
  1. Start the app:        npm start
  2. Open the forwarded port 4173 (the "Ports" panel has a one-click link).
  3. Start the coding agent:  gemini
     Pick "Sign in with Google" and complete the browser sign-in. A personal
     Google account needs no extra setup. A school or Workspace account may ask
     for a Google Cloud project id first.
  4. Paste the Level 3 prompt template from your event brief, then work ticket
     by ticket. Review every change before you accept it.

Good to know
  - Work only inside this repository. No network installs beyond package.json.
  - The full guide is in docs/CODESPACE.md.
  - If the agent hits a quota limit, wait for the reset or continue by hand.
  - Full manual (no agent) fallback: the same app runs locally with Node 22.

MSG