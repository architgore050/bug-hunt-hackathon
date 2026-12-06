#!/usr/bin/env bash
# Minimal organizer admin client for event-day operations (Bug Hunt CTF).
#
# Requires: curl, jq.
# Credentials come from the environment and are never printed.
#
# Usage:
#   export EVENT_BASE=http://127.0.0.1:15174/v1     # event stack (staff SPA nginx -> staff API)
#   export EVENT_EMAIL=organizer@example.com
#   export EVENT_PASSWORD='...'                      # never commit
#
#   scripts/event-admin.sh login
#   scripts/event-admin.sh stepup
#   scripts/event-admin.sh req GET  /admin/events
#   scripts/event-admin.sh req POST /admin/events/<id>/announcements \
#       '{"title":"Stage paused","body":"We paused the timer for 5 minutes.","audience":"all"}'
#   scripts/event-admin.sh verify
#
# The access token is cached at $EVENT_TOKEN_FILE (default /tmp/opencode/event-admin-token, mode 600).
# Re-run `login` when a request returns 401 (tokens live about 10 minutes).
set -euo pipefail

BASE="${EVENT_BASE:?set EVENT_BASE, e.g. http://127.0.0.1:15174/v1}"
EMAIL="${EVENT_EMAIL:?set EVENT_EMAIL}"
PASSWORD="${EVENT_PASSWORD:?set EVENT_PASSWORD (never commit)}"
TOKEN_FILE="${EVENT_TOKEN_FILE:-/tmp/opencode/event-admin-token}"

need() { command -v "$1" >/dev/null 2>&1 || { echo "missing dependency: $1" >&2; exit 1; }; }
need curl
need jq

mkdir -p "$(dirname "$TOKEN_FILE")"

login() {
  local resp
  resp=$(curl -fsS -X POST "$BASE/auth/login" \
    -H 'Content-Type: application/json' \
    -d "$(jq -n --arg e "$EMAIL" --arg p "$PASSWORD" '{email:$e,password:$p}')")
  printf '%s' "$resp" | jq -r '.access_token' > "$TOKEN_FILE"
  chmod 600 "$TOKEN_FILE"
  echo "login ok (token cached, not printed)"
}

token() {
  [ -s "$TOKEN_FILE" ] || login
  cat "$TOKEN_FILE"
}

stepup() {
  curl -fsS -X POST "$BASE/auth/step-up" \
    -H "Authorization: Bearer $(token)" \
    -H 'Content-Type: application/json' \
    -d "$(jq -n --arg p "$PASSWORD" '{password:$p}')" | jq -c '{step_up: (.step_up // .ok // true)}'
}

req() {
  local method="$1" path="$2" body="${3:-}"
  local args=(-fsS -X "$method" "$BASE$path" -H "Authorization: Bearer $(token)")
  if [ -n "$body" ]; then
    args+=(-H 'Content-Type: application/json' -d "$body")
  fi
  curl "${args[@]}" | jq -c .
}

verify() {
  req GET /admin/audit/verify
}

case "${1:-}" in
  login) login ;;
  stepup) stepup ;;
  req) shift; req "$@" ;;
  verify) verify ;;
  *)
    echo "usage: $0 {login|stepup|verify|req METHOD PATH [JSON]}" >&2
    exit 2
    ;;
esac
