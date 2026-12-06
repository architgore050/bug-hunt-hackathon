#!/usr/bin/env bash
# Container entrypoint for the per-student app-hosting workspace.
#
# Two independent jobs:
#
# 1. APP HOSTING (always on): serve the Marina challenge app on the container
#    ports the organizer mapped (Option A 4173, Option B 8081), bound to
#    0.0.0.0 so the per-student host port works over the LAN. Students try the
#    app from their own browser; nothing here opens a browser on the host.
#    Set AGENT_APP_AUTOSTART=0 to keep a container shell-only.
#
# 2. CODING-AGENT IDE (OFF by default): the durable tmux session with the
#    Codex / Gemini CLIs is only created when the organizer explicitly runs
#    with AGENT_HOSTING_ENABLED=1 (CLI --agents). tmux keeps a running agent
#    alive when the student's terminal closes or disconnects; after a
#    container restart the CLIs load their cached credentials and chat
#    history from the per-student volumes instead of asking for a new login.
set -uo pipefail

# Never open a browser in the container: URLs are printed for the student.
export BROWSER="${BROWSER:-/bin/true}"
export NO_BROWSER="${NO_BROWSER:-true}"
unset DISPLAY WAYLAND_DISPLAY

cd /workspaces/marina 2>/dev/null || cd /home/node

# --- 1. app hosting (the primary purpose of the container) -------------------
if [ "${AGENT_APP_AUTOSTART:-1}" = "1" ] && [ -f ./start-app.sh ]; then
  nohup bash ./start-app.sh >/tmp/marina-app.log 2>&1 &
  echo "Marina app starting in the background; log: /tmp/marina-app.log"
fi

# --- 2. optional coding-agent IDE --------------------------------------------
if [ "${AGENT_HOSTING_ENABLED:-0}" != "1" ]; then
  echo "Coding-agent IDE is off (AGENT_HOSTING_ENABLED=0); the app keeps serving."
  exec sleep infinity
fi

if ! tmux has-session -t agent 2>/dev/null; then
  tmux new-session -d -s agent -n shell -c /workspaces/marina
fi

# A second window is another terminal for the same student. Students can open
# more windows with `tmux new-window` and more clients with `tmux attach`.
if ! tmux list-windows -t agent -F '#{window_name}' 2>/dev/null | grep -qx shell2; then
  tmux new-window -d -t agent -n shell2 -c /workspaces/marina
fi

exec sleep infinity
