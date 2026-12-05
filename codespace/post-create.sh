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
  echo "Option A ready: run 'npm start' and open the forwarded port 4173."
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
  echo "Option B ready: run '.venv/bin/python main.py' (port 8081) or serve via nginx."
  echo
fi

# Make the Codex config directory early so first-run is clean.
mkdir -p "${CODEX_HOME:-$HOME/.codex}"

echo "Next steps:"
echo "  1. Sign in the coding agent with your OWN ChatGPT account:"
echo "       codex login --device-auth      # recommended in Codespaces (headless)"
echo "     then open the printed URL in your browser and enter the code."
echo "  2. Start a repair session from the Level 3 prompt template:"
echo "       codex"
echo "  3. Read .devcontainer/welcome.txt for the full walkthrough."
echo
echo "The event never issues, stores, or sees your ChatGPT token."