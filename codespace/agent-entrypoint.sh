#!/usr/bin/env bash
# Container entrypoint for the local per-student agent workspace.
#
# Recreates the durable tmux session on every container start. tmux keeps a
# running agent alive when the student's terminal closes or disconnects; after
# a container restart the CLIs load their cached credentials and chat history
# from the per-student volumes instead of asking for a new login.
#
# Both coding agents are on PATH and are launched by command: `codex` or
# `gemini`. The session starts as a plain shell so the student types the
# command they were told to use.
set -uo pipefail

# Never open a browser in the container: URLs are printed for the student.
export BROWSER="${BROWSER:-/bin/true}"
export NO_BROWSER="${NO_BROWSER:-true}"
unset DISPLAY WAYLAND_DISPLAY

cd /workspaces/marina 2>/dev/null || cd /home/node

if ! tmux has-session -t agent 2>/dev/null; then
  tmux new-session -d -s agent -n shell -c /workspaces/marina
fi

# A second window is another terminal for the same student. Students can open
# more windows with `tmux new-window` and more clients with `tmux attach`.
if ! tmux list-windows -t agent -F '#{window_name}' 2>/dev/null | grep -qx shell2; then
  tmux new-window -d -t agent -n shell2 -c /workspaces/marina
fi

exec sleep infinity
