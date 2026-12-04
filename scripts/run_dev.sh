#!/usr/bin/env bash
# Start the full local development stack (D0 profile) — the SAME three-process
# layout as the production manifests (REM-002 Wave 4 final wiring), one DB
# identity pair per process, just without containers:
#   1. PostgreSQL (auto-detected binaries) + roles/schemas
#   2. Migrations
#   3. Seed (dev-only demo data; pass --no-seed to skip)
#   4. THREE processes (docs/implementation/REM-002/DB_ROLE_MATRIX.md):
#      - participant API on :${RUN_DEV_PORT} (default 8100) — app_api. Launched with
#        the GT/admin env variables REMOVED (env -u): the participant app FAILS
#        CLOSED at startup if any GT-flavored variable reaches it, and dev must
#        exercise that boundary exactly like production (a GT URL exported in the
#        developer shell cannot leak into the public-origin process).
#      - staff/admin API on :8101 — admin_api (app schema) + gt_author (GT
#        authoring); initializes the gt engine explicitly at startup.
#      - evaluator: evaluator_worker.py (NOT the legacy worker.py) —
#        evaluator_app + gt_reader (read-only GT inside job handlers). The
#        entrypoint is identity-pinned: any other role pair refuses to boot.
#
# Usage: scripts/run_dev.sh [--no-seed] [--reset-seed]
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# Prefer the backend venv when it exists (backend/.venv), else python3.
if [ -z "${PYTHON:-}" ]; then
  if [ -x "$REPO_ROOT/backend/.venv/bin/python" ]; then
    PYTHON="$REPO_ROOT/backend/.venv/bin/python"
  else
    PYTHON="python3"
  fi
fi
# Dev cluster port (scripts/dev_db.sh default); keep backend/.env in sync.
PGPORT="${PGPORT:-5434}"

# Single source of truth for the API port (PR #115 review follow-up): the
# uvicorn launch below binds it and wait_for_api probes
# http://127.0.0.1:$RUN_DEV_PORT/health. Keeping the pair on one variable
# stops the bind and the probe from drifting apart. Default 8100; override
# with RUN_DEV_PORT=... (resolved at call time like the RUN_DEV_HEALTH_*
# knobs, so tests and callers can retune it without re-sourcing).
RUN_DEV_PORT="${RUN_DEV_PORT:-8100}"

# ---------------------------------------------------------------------------
# wait_for_api: bounded /health retry for the tail of this script (AUD-034).
# The old `sleep 2; curl ... | head -c 400` had no retry, printed a 503 or
# degraded body verbatim and still exited 0 (head succeeded on whatever curl
# emitted), so a dead or degraded API looked like a working stack. Kept as a
# standalone function and reachable through the RUN_DEV_LIB=1 lib-mode guard
# below so scripts/tests/test_run_dev_health.sh can source this file and
# exercise the retry/JSON-verification logic with a stubbed curl, without
# booting the dev stack.
wait_for_api() {
  # Knobs resolve at call time so tests (and callers) can retune them
  # between invocations without re-sourcing this file.
  local attempts="${RUN_DEV_HEALTH_ATTEMPTS:-30}"
  local interval="${RUN_DEV_HEALTH_INTERVAL:-1}"
  # Probe target follows the shared RUN_DEV_PORT knob (the same variable the
  # uvicorn launch below binds), never a second hardcoded 8100.
  local port="${RUN_DEV_PORT:-8100}"
  # Startup grace before the first probe: uvicorn needs a moment to bind the
  # port even in the happy path (the old script's unconditional sleep 2). It
  # is deliberately NOT counted against the attempt budget.
  local grace="${RUN_DEV_HEALTH_GRACE:-2}"
  local attempt=1
  local body=""
  sleep "$grace"
  while [ "$attempt" -le "$attempts" ]; do
    # Reset the capture at the start of every attempt: the failure print
    # below must report the LAST attempt's body (empty when curl itself
    # failed), never a body left over from an earlier attempt.
    body=""
    # curl -f makes HTTP >=400 fail the attempt (a 503 degraded reply is NOT
    # a success); 2>/dev/null keeps connection errors quiet because the
    # captured body below is what gets verified. The verifier exits non-zero
    # on any parse problem or non-"ok" status, so an empty or non-JSON body
    # (proxy error page) is a failed attempt, never a crash or false success.
    if body="$(curl -fsS --max-time 2 "http://127.0.0.1:${port}/health" 2>/dev/null)" \
       && printf '%s' "$body" | "$PYTHON" -c '
import json, sys
try:
    payload = json.load(sys.stdin)
except Exception:
    sys.exit(1)  # non-JSON body: failed attempt, not a crash
sys.exit(0 if isinstance(payload, dict) and payload.get("status") == "ok" else 1)
'; then
      printf '%s\n' "$body"
      return 0
    fi
    attempt=$((attempt + 1))
    # No trailing sleep after the final attempt: the failure path stays at
    # exactly `attempts` probes, which the logic test asserts.
    if [ "$attempt" -le "$attempts" ]; then
      sleep "$interval"
    fi
  done
  # Cap the last-body echo to its first line / 200 chars (PR #115 review
  # F-5): a proxy error page can be a full HTML document and the raw dump
  # was noise in the terminal. Parameter expansions, not pipes, so the
  # failure path itself cannot trip pipefail/SIGPIPE. The real evidence
  # lives in the log files pointed to below.
  local last_body="${body%%$'\n'*}"
  last_body="${last_body%%$'\r'*}"
  last_body="${last_body:0:200}"
  {
    echo "ERROR: API did not become healthy after $attempts attempts (last body: ${last_body:-<empty>})."
    echo "       Inspect $REPO_ROOT/logs/api.log and $REPO_ROOT/logs/worker.log, or retry with a bigger budget:"
    echo "       RUN_DEV_HEALTH_ATTEMPTS=120 RUN_DEV_HEALTH_INTERVAL=2 scripts/run_dev.sh"
  } >&2
  return 1
}

# Lib mode (tests source this file to reuse wait_for_api without starting a
# stack): stop after the definitions, before dev_db.sh/migrate/seed/nohup.
if [ "${RUN_DEV_LIB:-0}" = "1" ]; then
  return 0 2>/dev/null || exit 0
fi

bash "$REPO_ROOT/scripts/dev_db.sh"
DB=bughunt PGUSER="${PGUSER:-pgadmin}" PGPASSWORD="${PGPASSWORD:-}" "$REPO_ROOT/scripts/migrate.sh"

SEED_ARGS=""
for a in "$@"; do
  [ "$a" = "--no-seed" ] && SEED_ARGS="skip"
  [ "$a" = "--reset-seed" ] && SEED_ARGS="--reset"
done
# Strip PYTHONPATH: foreign entries (e.g. a sourced ROS install) rank ahead of
# venv site-packages and can shadow the pinned dependencies.
if [ "${SEED_ARGS:-}" != "skip" ]; then
  (cd "$REPO_ROOT/backend" && env -u PYTHONPATH "$PYTHON" seed.py $SEED_ARGS)
fi

mkdir -p "$REPO_ROOT/logs"
# Participant API (public origin): the GT/admin variables are stripped from
# its environment — the participant app's startup validation would refuse to
# boot with any of them set, and dev must exercise that boundary, not bypass
# it. This is the reduced-env equivalent of the compose `api` service and
# /etc/bughunt/bughunt.env.
# PR final R3 (reviewer 4 F-10): strip the GT role password vars a developer
# shell may still carry from the compose usage variables (GT_*_PASSWORD=...
# docker compose up). The remaining forbidden names — most notably the retired
# acknowledgment variable — are intentionally NOT named here (the
# check_no_evaluator_split.sh guard enforces zero occurrences of its string in
# manifests): the participant app's own fail-closed startup refuses to boot
# with ANY forbidden name present, by design, and the error names the
# variable.
# REM-002 review M-4: the DSN is passed explicitly (like the other two
# processes) so the documented PGPORT escape hatch reaches this process too —
# the settings default hardcodes 127.0.0.1:5434 and would silently ignore it.
# The bind port follows the shared RUN_DEV_PORT knob (PR #115 review): the
# same variable wait_for_api below probes, so bind and probe cannot drift.
(cd "$REPO_ROOT/backend" && nohup env -u PYTHONPATH -u DATABASE_URL_GT -u DATABASE_URL_ADMIN \
  -u GT_ADMIN_PASSWORD -u GT_READER_PASSWORD -u GT_AUTHOR_PASSWORD \
  DATABASE_URL_APP="postgresql+psycopg://app_api:app_api_dev@127.0.0.1:${PGPORT}/bughunt" \
  "$PYTHON" -m uvicorn app.participant_app:app --host 127.0.0.1 --port "${RUN_DEV_PORT}" > "$REPO_ROOT/logs/api.log" 2>&1 &)
# Staff/admin API (admin origin): own credential pair (admin_api + gt_author),
# explicit DSNs (defaults match the roles dev_db.sh creates on the dev
# cluster). Equivalent of the compose `staff-api` service and
# /etc/bughunt/bughunt-staff.env.
(cd "$REPO_ROOT/backend" && nohup env -u PYTHONPATH -u DATABASE_URL_ADMIN \
  DATABASE_URL_APP="postgresql+psycopg://admin_api:admin_api_dev@127.0.0.1:${PGPORT}/bughunt" \
  DATABASE_URL_GT="postgresql+psycopg://gt_author:gt_author_dev@127.0.0.1:${PGPORT}/bughunt" \
  "$PYTHON" -m uvicorn app.staff_app:app --host 127.0.0.1 --port 8101 > "$REPO_ROOT/logs/staff-api.log" 2>&1 &)
# Evaluator: the REAL entrypoint (evaluator_worker.py) on its own pinned
# identities — evaluator_app (app schema) + gt_reader (SELECT-only GT),
# explicit DSNs. Equivalent of the compose `worker` service and
# /etc/bughunt/bughunt-worker.env.
(cd "$REPO_ROOT/backend" && nohup env -u PYTHONPATH -u DATABASE_URL_ADMIN \
  DATABASE_URL_APP="postgresql+psycopg://evaluator_app:evaluator_app_dev@127.0.0.1:${PGPORT}/bughunt" \
  DATABASE_URL_GT="postgresql+psycopg://gt_reader:gt_reader_dev@127.0.0.1:${PGPORT}/bughunt" \
  "$PYTHON" evaluator_worker.py > "$REPO_ROOT/logs/worker.log" 2>&1 &)

# AUD-034 (upstream): fail honestly — bounded /health polling with curl -f
# and a JSON status=="ok" verifier replaces the old fixed `sleep 2` + bare
# `curl | head`, which printed a 503/degraded body and still exited 0. Both
# API origins are checked (the port override reaches wait_for_api's call-time
# lookup); the evaluator has no HTTP surface, so its liveness shows in
# logs/worker.log.
echo "Waiting for participant API on :${RUN_DEV_PORT} ..."
wait_for_api || exit 1
echo "Waiting for staff/admin API on :8101 ..."
RUN_DEV_PORT=8101 wait_for_api || exit 1
echo "Participant API:    http://127.0.0.1:${RUN_DEV_PORT}  (app_api only; no GT credential, fails closed if one is set)"
echo "Staff/admin API:    http://127.0.0.1:8101  (admin_api + gt_author; logs/staff-api.log)"
echo "Evaluator worker:   evaluator_worker.py  (evaluator_app + gt_reader; logs/worker.log)"
echo "E2E journey against this split stack:"
echo "  python scripts/e2e_journey.py --base http://127.0.0.1:${RUN_DEV_PORT} --staff-base http://127.0.0.1:8101"
