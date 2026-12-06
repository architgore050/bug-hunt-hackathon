#!/usr/bin/env bash
# Start the Marina app inside the workspace so the organizer's host port
# mapping can reach it.
#
# The app must listen on every interface: the Docker port mapping forwards to
# the container address, never to the container's loopback. Option A reads
# MARINA_HOST and serves UI + API on 4172; Option B is started through uvicorn
# on 4174 (nginx, the optional 4175 front, is not started here).
set -euo pipefail
cd "$(dirname "$0")"

if [ -f package.json ]; then
  export MARINA_HOST=0.0.0.0
  exec npm start
fi

if [ -f requirements.txt ]; then
  if [ ! -x .venv/bin/uvicorn ]; then
    echo "Dependencies are not installed yet; run .devcontainer/post-create.sh first." >&2
    exit 1
  fi
  exec .venv/bin/python -m uvicorn main:app --host 0.0.0.0 --port 4174
fi

echo "No Marina app found in this workspace." >&2
exit 1
