#!/usr/bin/env bash
# Start the full local development stack (D0 profile):
#   1. PostgreSQL (auto-detected binaries) + roles/schemas
#   2. Migrations
#   3. Seed (dev-only demo data; pass --no-seed to skip)
#   4. THREE processes (REM-002 Wave 1 process split):
#      - participant API on :8100, launched with the GT/admin env vars
#        REMOVED (env -u) — fail-closed proof in dev: the participant app
#        refuses to boot if any GT-flavored variable reaches it.
#      - staff/admin API on :8101 (holds the GT authoring URL).
#      - the evaluator worker (reads GT read-only inside job handlers).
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
# Participant API: the GT/admin variables are stripped from its environment —
# the participant app's startup validation would refuse to boot with any of
# them set, and dev must exercise that boundary, not bypass it.
(cd "$REPO_ROOT/backend" && nohup env -u PYTHONPATH -u DATABASE_URL_GT -u DATABASE_URL_ADMIN -u EVALUATOR_SPLIT \
  "$PYTHON" -m uvicorn app.participant_app:app --host 127.0.0.1 --port 8100 > "$REPO_ROOT/logs/api.log" 2>&1 &)
# Staff/admin API: keeps the GT authoring URL (env if exported, else the dev_db
# cluster default) and initializes the gt engine explicitly at startup.
(cd "$REPO_ROOT/backend" && nohup env -u PYTHONPATH \
  DATABASE_URL_GT="${DATABASE_URL_GT:-postgresql+psycopg://gt_admin:gt_admin_dev@127.0.0.1:5434/bughunt}" \
  "$PYTHON" -m uvicorn app.staff_app:app --host 127.0.0.1 --port 8101 > "$REPO_ROOT/logs/staff-api.log" 2>&1 &)
# Evaluator worker: the only other process that reads GT (read-only inside
# job handlers); it also initializes the gt engine explicitly.
(cd "$REPO_ROOT/backend" && nohup env -u PYTHONPATH -u DATABASE_URL_ADMIN \
  DATABASE_URL_GT="${DATABASE_URL_GT:-postgresql+psycopg://gt_admin:gt_admin_dev@127.0.0.1:5434/bughunt}" \
  "$PYTHON" worker.py > "$REPO_ROOT/logs/worker.log" 2>&1 &)

sleep 2
curl -s http://127.0.0.1:8100/health | head -c 400; echo
curl -s http://127.0.0.1:8101/health | head -c 400; echo
echo "Participant API:    http://127.0.0.1:8100  (no GT credential; fails closed if one is set)"
echo "Staff/admin API:    http://127.0.0.1:8101  (holds the GT authoring URL; logs/staff-api.log)"
echo "Evaluator worker:   worker.py  (GT reader inside job handlers; logs/worker.log)"
echo "E2E journey against this split stack:"
echo "  python scripts/e2e_journey.py --base http://127.0.0.1:8100 --staff-base http://127.0.0.1:8101"
