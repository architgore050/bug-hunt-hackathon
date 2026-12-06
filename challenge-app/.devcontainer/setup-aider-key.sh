#!/usr/bin/env bash
# Store your own provider API key outside the repository so it is never
# committed. The key is written to ~/.config/aider/env with mode 600.
#
# Usage:
#   bash .devcontainer/setup-aider-key.sh [gemini|openrouter|openai|anthropic|deepseek]
set -euo pipefail

PROVIDER="${1:-gemini}"
CONFIG_DIR="${HOME}/.config/aider"
CONFIG_FILE="${CONFIG_DIR}/env"

case "$PROVIDER" in
  gemini)     KEY_NAME="GEMINI_API_KEY";     DEFAULT_MODEL="gemini/gemini-2.5-flash" ;;
  openrouter) KEY_NAME="OPENROUTER_API_KEY"; DEFAULT_MODEL="openrouter/google/gemini-2.0-flash-exp:free" ;;
  openai)     KEY_NAME="OPENAI_API_KEY";     DEFAULT_MODEL="openai/gpt-4o-mini" ;;
  anthropic)  KEY_NAME="ANTHROPIC_API_KEY";  DEFAULT_MODEL="anthropic/claude-sonnet-4-5" ;;
  deepseek)   KEY_NAME="DEEPSEEK_API_KEY";  DEFAULT_MODEL="deepseek/deepseek-chat" ;;
  *)
    echo "Unknown provider '$PROVIDER'. Use: gemini, openrouter, openai, anthropic, deepseek" >&2
    exit 2
    ;;
esac

mkdir -p "$CONFIG_DIR"
chmod 700 "$CONFIG_DIR"

printf 'Paste your %s API key (input is hidden): ' "$PROVIDER"
read -r -s KEY
echo

if [ -z "$KEY" ]; then
  echo "No key entered. Nothing changed." >&2
  exit 1
fi

umask 077
{
  echo "# Aider credentials for this Codespace. Do not commit this file."
  # %q keeps keys and model names with quotes or spaces loadable by the shell.
  printf 'export %s=%q\n' "$KEY_NAME" "$KEY"
  printf 'export %s=%q\n' "AIDER_MODEL" "${AIDER_MODEL:-$DEFAULT_MODEL}"
  # Aider samples analytics at random by default; keep usage data local.
  echo "export AIDER_ANALYTICS=false"
} > "$CONFIG_FILE"
chmod 600 "$CONFIG_FILE"

echo "Saved to $CONFIG_FILE (mode 600, outside the repository)."
echo "Start the agent with: bash .devcontainer/start-aider.sh"