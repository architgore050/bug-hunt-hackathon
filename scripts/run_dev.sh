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
(cd "$REPO_ROOT/backend" && nohup env -u PYTHONPATH -u DATABASE_URL_GT -u DATABASE_URL_ADMIN \
  -u GT_ADMIN_PASSWORD -u GT_READER_PASSWORD -u GT_AUTHOR_PASSWORD \
  DATABASE_URL_APP="postgresql+psycopg://app_api:app_api_dev@127.0.0.1:${PGPORT}/bughunt" \
  "$PYTHON" -m uvicorn app.participant_app:app --host 127.0.0.1 --port 8100 > "$REPO_ROOT/logs/api.log" 2>&1 &)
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

sleep 2
curl -s http://127.0.0.1:8100/health | head -c 400; echo
curl -s http://127.0.0.1:8101/health | head -c 400; echo
echo "Participant API:    http://127.0.0.1:8100  (app_api only; no GT credential, fails closed if one is set)"
echo "Staff/admin API:    http://127.0.0.1:8101  (admin_api + gt_author; logs/staff-api.log)"
echo "Evaluator worker:   evaluator_worker.py  (evaluator_app + gt_reader; logs/worker.log)"
echo "E2E journey against this split stack:"
echo "  python scripts/e2e_journey.py --base http://127.0.0.1:8100 --staff-base http://127.0.0.1:8101"
