#!/usr/bin/env bash
# Start the full local development stack (D0 profile) — the SAME three-process
# layout as the production manifests (REM-002 Wave 4 final wiring), one DB
# identity pair per process, just without containers:
#   1. PostgreSQL (auto-detected binaries) + roles/schemas
#   2. Migrations
#   3. Seed (dev-only demo data; pass --no-seed to skip)
#   4. THREE processes (docs/implementation/REM-002/DB_ROLE_MATRIX.md):
#      - participant API on :8100 — app_api. Launched with the GT/admin env
#        variables REMOVED (env -u): the participant app FAILS CLOSED at
#        startup if any GT-flavored variable reaches it, and dev must
#        exercise that boundary exactly like production (a GT URL exported in
#        the developer shell cannot leak into the public-origin process).
#      - staff/admin API on :8101 — admin_api (app schema) + gt_author (GT
#        authoring); initializes the gt engine explicitly at startup.
#      - evaluator: evaluator_worker.py (NOT the legacy worker.py) —
#        evaluator_app + gt_reader (read-only GT inside job handlers). The
#        entrypoint is identity-pinned: any other role pair refuses to boot.
#
# PR #71 review finding 6 (P3): startup is now VERIFIED, not assumed. The
# launcher polls /readyz (readiness, not liveness) on BOTH APIs with
# curl --fail, and waits for the evaluator's real startup marker in
# logs/worker.log before reporting success. An ERR/EXIT trap kills the three
# processes it started ONLY when a step fails or the launcher is
# interrupted; on a verified start they are left running (detached) and their
# PIDs are printed.
#
# Usage: scripts/run_dev.sh [--no-seed] [--reset-seed]
set -Eeuo pipefail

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
# Readiness budget (seconds) per process: bounded poll, 1 s interval, no
# fixed sleeps (finding 6). 60 s is generous for a cold venv import + engine
# boot probes, and short enough that a genuinely stuck boot fails the
# launcher instead of handing the operator a half-started stack.
READY_TIMEOUT_S=60

# --- cleanup contract (finding 6) ------------------------------------------------
# PIDs of the processes THIS launcher started (empty until spawned). The EXIT
# trap stops them ONLY when the launcher did not reach a verified start
# (LAUNCH_OK empty: a failed prerequisite step, a readiness timeout, or an
# INT/TERM while the launcher is in the foreground). On success the trap is a
# no-op and the three processes keep running after the launcher exits
# (nohup-detached, so closing the terminal does not kill them either).
PARTICIPANT_PID=""
STAFF_PID=""
WORKER_PID=""
LAUNCH_OK=""

cleanup() {
  local status=$?
  if [ -z "$LAUNCH_OK" ]; then
    echo >&2
    echo "run_dev.sh: launcher failed or was interrupted (exit $status); stopping the processes it started." >&2
    local pid
    for pid in "$PARTICIPANT_PID" "$STAFF_PID" "$WORKER_PID"; do
      if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
        kill "$pid" 2>/dev/null || true
        echo "run_dev.sh: stopped pid $pid" >&2
      fi
    done
  fi
  exit "$status"
}
# ERR prints where the launcher failed (set -E makes the trap fire inside
# functions and subshells too); the EXIT trap does the actual cleanup.
trap cleanup EXIT
trap 'echo "run_dev.sh: failing at line $LINENO (command: ${BASH_COMMAND})" >&2' ERR
trap 'exit 130' INT
trap 'exit 143' TERM

# Pre-flight (finding 6): a port already held by an older stack is the
# classic dev failure mode. The new uvicorn dies with "address already in
# use" while a readiness probe would be answered by the OLD process, so a
# naive poll reports success for a stack that is not the one this launcher
# started. Refuse to launch an API whose port is already accepting
# connections, and tell the operator an earlier stack is probably still up
# (its PIDs were printed when it was launched). Pure TCP connect check
# (/dev/tcp): the kernel answers whether anything accepts connections, with
# no HTTP semantics and no status-code ambiguity.
require_free_port() {
  local port="$1" name="$2"
  if (exec 3<>"/dev/tcp/127.0.0.1/${port}") 2>/dev/null; then
    echo "run_dev.sh: ${name} port ${port} is already in use; an earlier stack is probably still running." >&2
    echo "run_dev.sh: stop it first (the PIDs were printed when it was launched), then re-run." >&2
    return 1
  fi
}

require_free_port 8100 "participant API"
require_free_port 8101 "staff/admin API"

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


# Launch one background process and echo its PID. `exec` inside the subshell
# guarantees the captured $! is the PID that BECOMES the server process (the
# nohup/env wrappers exec, they do not fork), so the kill -0 liveness checks
# and the cleanup trap address the real process, not a wrapper shell. The
# fd redirect happens before the exec, so the process writes to the log file
# and the caller's command-substitution pipe closes immediately; the child is
# then orphaned (reparented to init, nohup-protected) exactly like the
# previous `( ... &)` wiring, which also means a dead child is reaped by init
# right away and kill -0 really reports death (a direct child of this shell
# would linger as a zombie and mask the failure).
launch_bg() {
  local log="$1"
  shift
  (cd "$REPO_ROOT/backend" && exec nohup "$@" > "$log" 2>&1 < /dev/null) &
  echo $!
}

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
# D-005 (resolved): VERIFICATION_SECRET is set on ALL THREE processes (the
# audit-chain family keys off it); a worker-only setting would mint chain
# links the APIs cannot verify at release time (mixed roots). The dev default
# must NEVER reach a production manifest (the placeholder gate refuses the
# spelling; production injects the real value via /etc/bughunt/bughunt.env).
PARTICIPANT_PID=$(launch_bg "$REPO_ROOT/logs/api.log" \
  env -u PYTHONPATH -u DATABASE_URL_GT -u DATABASE_URL_ADMIN \
  -u GT_ADMIN_PASSWORD -u GT_READER_PASSWORD -u GT_AUTHOR_PASSWORD \
  DATABASE_URL_APP="postgresql+psycopg://app_api:app_api_dev@127.0.0.1:${PGPORT}/bughunt" \
  VERIFICATION_SECRET="${VERIFICATION_SECRET:-dev-verification-secret-not-for-production-0123456789abcdef}" \
  "$PYTHON" -m uvicorn app.participant_app:app --host 127.0.0.1 --port 8100)

# Staff/admin API (admin origin): own credential pair (admin_api + gt_author),
# explicit DSNs (defaults match the roles dev_db.sh creates on the dev
# cluster). Equivalent of the compose `staff-api` service and
# /etc/bughunt/bughunt-staff.env. No JWT_SECRET_STAFF here: the Settings dev
# default covers development (production injects it via the env file; see
# DEPLOYMENT_RUNBOOK §6.0).
STAFF_PID=$(launch_bg "$REPO_ROOT/logs/staff-api.log" \
  env -u PYTHONPATH -u DATABASE_URL_ADMIN \
  DATABASE_URL_APP="postgresql+psycopg://admin_api:admin_api_dev@127.0.0.1:${PGPORT}/bughunt" \
  DATABASE_URL_GT="postgresql+psycopg://gt_author:gt_author_dev@127.0.0.1:${PGPORT}/bughunt" \
  VERIFICATION_SECRET="${VERIFICATION_SECRET:-dev-verification-secret-not-for-production-0123456789abcdef}" \
  "$PYTHON" -m uvicorn app.staff_app:app --host 127.0.0.1 --port 8101)

# Evaluator: the REAL entrypoint (evaluator_worker.py) on its own pinned
# identities — evaluator_app (app schema) + gt_reader (SELECT-only GT),
# explicit DSNs. Equivalent of the compose `worker` service and
# /etc/bughunt/bughunt-worker.env. D-005 (resolved): the worker carries the
# VERIFICATION_SECRET receipt root and no token-signing root of any portal;
# the dev default below keeps local boot one-command and must NEVER reach a
# production manifest (the production value comes from
# /etc/bughunt/bughunt-worker.env).
WORKER_PID=$(launch_bg "$REPO_ROOT/logs/worker.log" \
  env -u PYTHONPATH -u DATABASE_URL_ADMIN \
  DATABASE_URL_APP="postgresql+psycopg://evaluator_app:evaluator_app_dev@127.0.0.1:${PGPORT}/bughunt" \
  DATABASE_URL_GT="postgresql+psycopg://gt_reader:gt_reader_dev@127.0.0.1:${PGPORT}/bughunt" \
  VERIFICATION_SECRET="${VERIFICATION_SECRET:-dev-verification-secret-not-for-production-0123456789abcdef}" \
  "$PYTHON" evaluator_worker.py)

# --- readiness verification (finding 6) ------------------------------------------
# Readiness, not liveness: /readyz proves migrations are applied and the
# app.jobs / feature_flags tables exist (REM-056), so a booting API that has
# not migrated yet is reported NOT ready. The participant /readyz is
# GT-independent by construction (http_stack.add_readyz_endpoint), so polling
# it does not couple this launcher to the GT plane. curl --fail turns an HTTP
# 503 into a poll iteration instead of a silent "success"; --max-time keeps a
# hung connect from stalling the loop; the kill -0 check fails fast when the
# process died (bad DSN, identity pinning, port clash) instead of waiting out
# the budget. Readiness needs TWO consecutive confirmed probes one interval
# apart with the process alive: a process that failed to bind its port can
# answer one probe via whatever already holds the port and die immediately
# after (observed in review testing: uvicorn completes app startup, then hits
# "address already in use" ~20 ms later).
wait_for_readyz() {
  local name="$1" url="$2" pid="$3" log="$4"
  local deadline=$((SECONDS + READY_TIMEOUT_S))
  local confirmed=0
  while [ "$SECONDS" -lt "$deadline" ]; do
    if curl --fail --silent --show-error --max-time 2 "$url" > /dev/null 2>&1 \
       && kill -0 "$pid" 2>/dev/null; then
      confirmed=$((confirmed + 1))
      if [ "$confirmed" -ge 2 ]; then
        echo "run_dev.sh: $name is ready at $url (pid $pid)"
        return 0
      fi
      sleep 1
      continue
    fi
    confirmed=0
    if ! kill -0 "$pid" 2>/dev/null; then
      echo "run_dev.sh: $name exited before becoming ready; last lines of $log:" >&2
      tail -n 20 "$log" >&2 || true
      return 1
    fi
    sleep 1
  done
  echo "run_dev.sh: $name did not become ready within ${READY_TIMEOUT_S}s; last lines of $log:" >&2
  tail -n 20 "$log" >&2 || true
  return 1
}

# The evaluator has no HTTP surface, so readiness is its LOG MARKER:
# worker.run_loop() prints "worker starting (handlers: ..." only AFTER
# evaluator_worker.py's two engine boot probes passed (REM-002 review M-2),
# so seeing it proves the process booted on evaluator_app + gt_reader and
# registered every job handler. The marker is written into this launcher's
# freshly truncated log file, so a hit can only come from the process this
# launcher started; the kill -0 in the same condition catches a process that
# dies before or right after reaching it (bad DSN, identity mismatch,
# missing VERIFICATION_SECRET).
wait_for_worker() {
  local pid="$1" log="$2"
  local deadline=$((SECONDS + READY_TIMEOUT_S))
  while [ "$SECONDS" -lt "$deadline" ]; do
    if grep -q "worker starting (handlers:" "$log" 2>/dev/null \
       && kill -0 "$pid" 2>/dev/null; then
      echo "run_dev.sh: evaluator worker is ready (pid $pid, startup marker in $log)"
      return 0
    fi
    if ! kill -0 "$pid" 2>/dev/null; then
      echo "run_dev.sh: evaluator worker exited before reaching its startup marker; last lines of $log:" >&2
      tail -n 30 "$log" >&2 || true
      return 1
    fi
    sleep 1
  done
  echo "run_dev.sh: evaluator worker did not reach its startup marker within ${READY_TIMEOUT_S}s; last lines of $log:" >&2
  tail -n 30 "$log" >&2 || true
  return 1
}

wait_for_readyz "participant API" "http://127.0.0.1:8100/readyz" "$PARTICIPANT_PID" "$REPO_ROOT/logs/api.log"
wait_for_readyz "staff/admin API" "http://127.0.0.1:8101/readyz" "$STAFF_PID" "$REPO_ROOT/logs/staff-api.log"
wait_for_worker "$WORKER_PID" "$REPO_ROOT/logs/worker.log"

# Only now is the launch verified: the EXIT trap above becomes a no-op and
# the three processes stay up after this script exits.
LAUNCH_OK=1
echo "Participant API:    http://127.0.0.1:8100  (app_api only; no GT credential, fails closed if one is set) — pid $PARTICIPANT_PID, logs/api.log"
echo "Staff/admin API:    http://127.0.0.1:8101  (admin_api + gt_author; logs/staff-api.log) — pid $STAFF_PID"
echo "Evaluator worker:   evaluator_worker.py  (evaluator_app + gt_reader; logs/worker.log) — pid $WORKER_PID"
echo "E2E journey against this split stack:"
echo "  python scripts/e2e_journey.py --base http://127.0.0.1:8100 --staff-base http://127.0.0.1:8101"
