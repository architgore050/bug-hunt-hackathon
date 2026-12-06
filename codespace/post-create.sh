#!/usr/bin/env bash
# Post-create setup for the Fall Back coding-agent Codespace.
#
# Runs once, after the container is built and the repository is checked out.
# It installs the challenge app's dependencies for whichever option this
# Codespace was created from, then prints the sign-in and run instructions.
#
# It bakes in NO secret. The student authenticates the Codex CLI with their own
# ChatGPT account at first use; that credential is written under $CODEX_HOME
# and never touches the repository.
set -euo pipefail

cd "$(dirname "$0")/.."
REPO_ROOT="$(pwd)"

echo "== Fall Back coding-agent workspace =="
echo "Repository: ${REPO_ROOT}"
echo

# Option A: Node/Express + SQLite (server.js, package.json).
if [ -f package.json ]; then
  echo "Detected Option A (Node/Express). Installing npm dependencies..."
  if [ -f package-lock.json ]; then
    npm ci --no-audit --no-fund || npm install --no-audit --no-fund
  else
    npm install --no-audit --no-fund
  fi
  echo "Option A ready: run 'bash start-app.sh' and open your mapped port (or the forwarded port 4172 in a Codespace; the split frontend server is 4173)."
  echo
fi

# Option B: FastAPI + SQLite + nginx (main.py, requirements.txt).
# The app requires Python 3.12 or newer; prefer the image's python3.12.
if [ -f requirements.txt ]; then
  echo "Detected Option B (FastAPI). Installing Python dependencies..."
  PY=python3
  if command -v python3.12 >/dev/null 2>&1; then PY=python3.12; fi
  # Prefer a local virtualenv so nothing is installed system-wide.
  if [ ! -d .venv ]; then
    "$PY" -m venv .venv
  fi
  ./.venv/bin/pip install --upgrade pip >/dev/null
  ./.venv/bin/pip install -r requirements.txt
  echo "Option B ready: run 'bash start-app.sh' and open your mapped port (or the forwarded port 4174 in a Codespace; the nginx front is 4175)."
  echo
fi

# Make both agent config directories early so first-run is clean.
mkdir -p "${CODEX_HOME:-$HOME/.codex}" "$HOME/.gemini"

echo "Next steps:"
echo "  1. In a local container, attach to the durable session first:"
echo "       tmux attach -t agent"
echo "  2. Sign in an agent with your OWN account (both print a URL for YOUR device):"
echo "       codex login --device-auth      # ChatGPT account"
echo "       gemini                         # Google account, choose Sign in with Google"
echo "  3. Start a repair session from the Level 3 prompt template:"
echo "       codex       # or: gemini"
echo "  4. Read .devcontainer/welcome.txt for the full walkthrough."
echo
echo "The event never issues, stores, or sees your account token."