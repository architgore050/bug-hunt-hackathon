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

# sshd state is per student and survives restarts in the home volume.
if [ ! -f "$HOME/.ssh/ssh_host_ed25519_key" ]; then
  ssh-keygen -q -t ed25519 -N '' -f "$HOME/.ssh/ssh_host_ed25519_key"
fi
if [ -s "$HOME/.ssh/authorized_keys" ]; then
  chmod 600 "$HOME/.ssh/authorized_keys"
else
  echo "[agent] WARNING: no authorized_keys in this container; nobody can log in." >&2
fi

# The launcher seeds the workspace with node_modules when it can; this covers
# a tree seeded without them.
if [ -f /workspaces/package.json ] && [ ! -d /workspaces/node_modules ]; then
  echo "[agent] installing workspace dependencies..." >&2
  (cd /workspaces && npm ci --no-audit --no-fund) \
    || echo "[agent] npm ci failed; run it manually in /workspaces" >&2
fi

cd /workspaces 2>/dev/null || cd "$HOME"

# sshd stays in the foreground so the container lives exactly as long as it.
exec /usr/sbin/sshd -D -e -f /etc/ssh/sshd_config_student
