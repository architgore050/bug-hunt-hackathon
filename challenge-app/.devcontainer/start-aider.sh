#!/usr/bin/env bash
# Launch Aider against the Marina repository. Sources your saved key (if any)
# and refuses to start without one, so you never run the agent unauthenticated.
#
# Any extra arguments are passed straight to Aider, for example:
#   bash .devcontainer/start-aider.sh --model <provider>/<model>
set -euo pipefail

cd "$(dirname "$0")/.."

CONFIG_FILE="${HOME}/.config/aider/env"
if [ -f "$CONFIG_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$CONFIG_FILE"
  set +a
fi

KEYS="GEMINI_API_KEY OPENROUTER_API_KEY OPENAI_API_KEY ANTHROPIC_API_KEY DEEPSEEK_API_KEY"
have_key=""
for name in $KEYS; do
  if [ -n "${!name:-}" ]; then
    have_key="$name"
    break
  fi
done

if [ -z "$have_key" ]; then
  cat >&2 <<'EOF'
No API key found. The event does not provide one.

  bash .devcontainer/setup-aider-key.sh gemini

Then run this script again.
EOF
  exit 1
fi

if ! command -v aider >/dev/null 2>&1; then
  echo "Aider is not installed here. Open this in the Codespace, or run: pipx install aider-chat" >&2
  exit 1
fi

echo "[marina] Using key from ${have_key}."

MODEL_ARGS=()
if [ -n "${AIDER_MODEL:-}" ]; then
  MODEL_ARGS=(--model "$AIDER_MODEL")
fi

echo "[marina] Starting Aider. Type /help for commands, /exit to quit."
exec aider "${MODEL_ARGS[@]}" "$@"