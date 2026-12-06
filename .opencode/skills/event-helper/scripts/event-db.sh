#!/usr/bin/env bash
# Owner-level SQL access for event-day break-glass operations (Bug Hunt CTF).
#
# Targets the event compose stack by default: project bughunt-event, service
# postgres, owner role pgadmin, database bughunt.
#
# Usage:
#   scripts/event-db.sh "SELECT level_no, node FROM app.participant_pointers LIMIT 5;"
#   scripts/event-db.sh --file /tmp/query.sql
#   scripts/event-db.sh --snapshot /tmp/pre-change.dump
#   scripts/event-db.sh --restore  /tmp/pre-change.dump
#
# Dev cluster instead of the event stack:
#   EVENT_PGHOST=127.0.0.1 EVENT_PGPORT=5434 scripts/event-db.sh "..."
#
# Overrides: EVENT_COMPOSE_PROJECT, EVENT_ENV_FILE, EVENT_COMPOSE_OVERRIDE,
#            EVENT_PGUSER, EVENT_DB, EVENT_PGHOST, EVENT_PGPORT.
# Secrets are read from the env file by docker compose; they are never printed.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
PROJECT="${EVENT_COMPOSE_PROJECT:-bughunt-event}"
ENV_FILE="${EVENT_ENV_FILE:-$REPO_ROOT/logs/env.event.local}"
OVERRIDE="${EVENT_COMPOSE_OVERRIDE:-$REPO_ROOT/logs/compose.event.override.yml}"
PGUSER="${EVENT_PGUSER:-pgadmin}"
DB="${EVENT_DB:-bughunt}"

compose() {
  local args=(-p "$PROJECT" --env-file "$ENV_FILE" -f "$REPO_ROOT/docker-compose.yml")
  if [ -f "$OVERRIDE" ]; then
    args+=(-f "$OVERRIDE")
  fi
  docker compose "${args[@]}" "$@"
}

run_psql() {
  if [ -n "${EVENT_PGHOST:-}" ]; then
    psql -h "$EVENT_PGHOST" -p "${EVENT_PGPORT:-5434}" -U "$PGUSER" -d "$DB" "$@"
  else
    compose exec -T postgres psql -U "$PGUSER" -d "$DB" "$@"
  fi
}

case "${1:-}" in
  --snapshot)
    out="${2:?usage: --snapshot FILE}"
    if [ -n "${EVENT_PGHOST:-}" ]; then
      pg_dump -h "$EVENT_PGHOST" -p "${EVENT_PGPORT:-5434}" -U "$PGUSER" -Fc "$DB" > "$out"
    else
      compose exec -T postgres pg_dump -U "$PGUSER" -Fc "$DB" > "$out"
    fi
    echo "snapshot written: $out ($(stat -c%s "$out") bytes)"
    ;;
  --restore)
    in="${2:?usage: --restore FILE}"
    echo "RESTORING $in into $DB (overwrites data); stop api and worker first" >&2
    if [ -n "${EVENT_PGHOST:-}" ]; then
      pg_restore -h "$EVENT_PGHOST" -p "${EVENT_PGPORT:-5434}" -U "$PGUSER" -d "$DB" --clean --if-exists "$in"
    else
      compose exec -T postgres pg_restore -U "$PGUSER" -d "$DB" --clean --if-exists < "$in"
    fi
    ;;
  --file)
    run_psql -f - < "${2:?usage: --file FILE}"
    ;;
  "")
    echo "usage: $0 \"SQL\" | --file FILE | --snapshot FILE | --restore FILE" >&2
    exit 2
    ;;
  *)
    run_psql -c "$1"
    ;;
esac
