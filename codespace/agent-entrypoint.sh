#!/usr/bin/env bash
# Container entrypoint for the local per-student agent workspace.
#
# Recreates the durable tmux session on every container start. tmux keeps the
# agent alive when the student's terminal closes or disconnects; after a
# container restart the Codex chat is resumed from the per-student
# $CODEX_HOME volume instead of being replayed or re-authenticated.
set -uo pipefail

# Never open a browser in the container: URLs are printed for the student.
export BROWSER="${BROWSER:-/bin/false}"
unset DISPLAY WAYLAND_DISPLAY

cd /workspaces/marina 2>/dev/null || cd /home/node

if ! tmux has-session -t agent 2>/dev/null; then
  tmux new-session -d -s agent -n codex -c /workspaces/marina /usr/local/bin/agent-run.sh
fi

# A second window is a plain shell for a second terminal. Students can open
# more terminals with `tmux new-window` and more clients with `tmux attach`.
if ! tmux list-windows -t agent -F '#{window_name}' 2>/dev/null | grep -qx shell; then
  tmux new-window -d -t agent -n shell -c /workspaces/marina
fi

exec sleep infinity
