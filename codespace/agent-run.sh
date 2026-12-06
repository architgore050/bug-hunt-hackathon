#!/usr/bin/env bash
# Launch or resume Codex inside the durable tmux window.
#
# Credentials and chat history live in $CODEX_HOME, a per-student volume, so a
# relaunch after a disconnect or a container restart does not ask for a new
# login. A browser is never opened here: the sign-in URL is printed for the
# student to open on their own laptop.
set -uo pipefail

export BROWSER="${BROWSER:-/bin/false}"
unset DISPLAY WAYLAND_DISPLAY

cd /workspaces/marina 2>/dev/null || cd /home/node

if codex login status >/dev/null 2>&1; then
  # Cached credential present: resume the most recent chat, no re-login.
  codex resume --last || codex
  exec bash -l
fi

cat <<'EOF'
Not signed in yet. Sign in with YOUR OWN ChatGPT account:
    codex login --device-auth
Open the printed URL on your own laptop or phone, never on the organizer host.
After signing in, relaunch the agent with:  codex resume --last
EOF

exec bash -l
