#!/usr/bin/env bash
# Runs once when the Codespace is created. Installs the app dependencies and
# prints the next steps. Safe to re-run.
set -euo pipefail

cd "$(dirname "$0")/.."

echo "[marina] Node: $(node --version)"
echo "[marina] Aider: $(aider --version 2>/dev/null || echo 'not found')"

echo "[marina] Installing Node dependencies..."
if [ -f package-lock.json ]; then
  npm ci --no-audit --no-fund || npm install --no-audit --no-fund
else
  npm install --no-audit --no-fund
fi

cat <<'EOF'

[marina] Codespace ready.

  1. Read CODESPACE.md for the rules and the quick start.
  2. Set your own API key:  bash .devcontainer/setup-aider-key.sh gemini
  3. Start the agent:       bash .devcontainer/start-aider.sh

No key is provided by the event. You bring your own free-tier key.
EOF