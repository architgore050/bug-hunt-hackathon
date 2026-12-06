#!/usr/bin/env bash
# First-boot setup for one student agent container.
#
# Runs as the unprivileged "node" user on every container start and is
# idempotent: it prepares the per-student home volume (shell skeleton, sshd
# host key, authorized keys), makes sure the workspace has dependencies, then
# hands the container to sshd in the foreground.
set -euo pipefail

HOME="${HOME:-/home/node}"

# A new home volume gets the shell skeleton once. The marker lives in the
# volume, so restarts and image upgrades do not overwrite student files.
if [ ! -f "$HOME/.container-initialized" ]; then
  mkdir -p "$HOME/.ssh" "$HOME/.config/aider"
  cp -a /opt/home-skel/. "$HOME/" 2>/dev/null || true
  touch "$HOME/.container-initialized"
fi

chmod 700 "$HOME/.ssh" "$HOME/.config/aider" 2>/dev/null || true

# Docker -e variables reach PID 1 only, not SSH sessions. Save the port map
# where the per-student helper commands can read it.
mkdir -p "$HOME/.config/marina"
{
  echo "STUDENT_ID='${STUDENT_ID:-}'"
  echo "SSH_PORT='${SSH_PORT:-}'"
  echo "APP_PORT='${APP_PORT:-}'"
  echo "APP_URL='${APP_URL:-}'"
  echo "PUBLIC_HOST='${PUBLIC_HOST:-}'"
} > "$HOME/.config/marina/ports.env"
chmod 600 "$HOME/.config/marina/ports.env"

# sshd state is per student and survives restarts in the home volume.
if [ ! -f "$HOME/.ssh/ssh_host_ed25519_key" ]; then
  ssh-keygen -q -t ed25519 -N '' -f "$HOME/.ssh/ssh_host_ed25519_key"
fi
if [ -s "$HOME/.ssh/authorized_keys" ]; then
  chmod 600 "$HOME/.ssh/authorized_keys"
else
  echo "[agent] WARNING: no authorized_keys in this container; nobody can log in." >&2
fi

# Aider wants a git repo for its diffs and undo. The seeded tree has no .git,
# so make a clean one once (the tree's .gitignore keeps node_modules out).
if [ -d /workspaces ] && [ ! -d /workspaces/.git ] && [ -f /workspaces/package.json ]; then
  git -C /workspaces init -q
  git -C /workspaces add -A
  git -C /workspaces -c user.email=student@local -c user.name=student \
    commit -qm "initial workspace" || true
fi

# The launcher seeds the workspace with node_modules when it can; this covers
# a tree seeded without them.
if [ -f /workspaces/package.json ] && [ ! -d /workspaces/node_modules ]; then
  echo "[agent] installing workspace dependencies..." >&2
  (cd /workspaces && npm ci --no-audit --no-fund) \
    || echo "[agent] npm ci failed; run it manually in /workspaces" >&2
fi

cd /workspaces 2>/dev/null || cd "$HOME"

# Restore the durable agent session after a container restart. The live tmux
# server cannot survive a restart, but the cached key and chat history in the
# volumes can, so the session comes back logged in with the previous context.
if [ -f "$HOME/.config/aider/env" ] && ! tmux has-session -t agent 2>/dev/null; then
  tmux new-session -d -s agent -c "$PWD" "agent-run" \
    || echo "[agent] could not restore the agent session" >&2
fi

# sshd stays in the foreground so the container lives exactly as long as it.
exec /usr/sbin/sshd -D -e -f /etc/ssh/sshd_config_student
