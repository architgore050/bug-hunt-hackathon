#!/usr/bin/env bash
set -euo pipefail

# Run a safe read-heavy peak load test (30-40 concurrent participant sessions).
# Usage:
#   scripts/run_peak_load_test.sh [BASE_URL] [USERS] [SECONDS] [CREDENTIALS_JSON]
# Example:
#   scripts/run_peak_load_test.sh http://127.0.0.1:8100 40 60 /home/devansh/.opencode/tmp/event_credentials_clean.json

BASE_URL="${1:-http://127.0.0.1:8100}"
USERS="${2:-40}"
SECONDS="${3:-60}"
CREDS_JSON="${4:-}"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="${PYTHON_BIN:-$ROOT/backend/.venv/bin/python}"
if [[ ! -x "$PYTHON_BIN" ]]; then
  PYTHON_BIN="python3"
fi

ARGS=("$ROOT/scripts/load_test_peak.py" --base "$BASE_URL" --users "$USERS" --seconds "$SECONDS")
if [[ -n "$CREDS_JSON" ]]; then
  ARGS+=(--credentials-json "$CREDS_JSON")
fi

echo "Running peak load test: base=$BASE_URL users=$USERS seconds=$SECONDS"
exec "$PYTHON_BIN" "${ARGS[@]}"
