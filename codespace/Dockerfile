# Devcontainer image for the optional Fall Back coding-agent workspace.
#
# Base: Microsoft's Node 22 devcontainer image (Node 22, npm, git, and a
# non-root `node` user with passwordless sudo). It is public and free.
#
# On top we add:
#   - Python 3 + pip + nginx, so the same image runs BOTH challenge options
#     (Option A is Node/Express on :4172, with a split frontend server on :4173;
#     Option B is FastAPI on :4174, with nginx on :4175).
#     A standalone CPython 3.12 (python3.12, via uv) satisfies Option B's
#     "Python 3.12 or newer" requirement; system python3 (3.11) stays for any
#     incidental tooling.
#   - The OpenAI Codex CLI (@openai/codex), the coding agent whose first-run
#     flow is "Sign in with ChatGPT". The student signs in with their OWN
#     ChatGPT account; no token, key, or credential is baked into this image.
#
# No secret is added in any layer. The student's Codex credentials are created
# at sign-in time under $CODEX_HOME (/home/node/.codex) and never committed.
FROM mcr.microsoft.com/devcontainers/javascript-node:1-22-bookworm

USER root

# Python 3, pip, nginx and tmux cover the Option B (FastAPI + SQLite + nginx)
# tree and the durable per-student terminal session used by the local runner.
# build-essential and libpq-dev are not needed; both options use SQLite only.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        python3 \
        python3-pip \
        python3-venv \
        nginx \
        tmux \
        ca-certificates \
        curl \
    && rm -rf /var/lib/apt/lists/*

# uv installs a standalone CPython 3.12 so Option B ("Python 3.12 or newer")
# works regardless of the Debian base's system python3 version. World-readable
# so the non-root `node` user can build venvs from it. No secret involved.
RUN curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh
ENV UV_PYTHON_INSTALL_DIR=/opt/uv-python
RUN uv python install 3.12 \
    && ln -sf "$(uv python find 3.12)" /usr/local/bin/python3.12 \
    && chmod -R a+rX /opt/uv-python

# Install the two coding agents globally for every user. Both packages are the
# canonical distributions published by their vendors; do not substitute
# look-alike third-party packages. This installs the harnesses only, never a
# credential. Gemini CLI is pinned so an image rebuild is reproducible; bump it
# deliberately.
RUN npm install -g @openai/codex @google/gemini-cli@0.72.0

# Pre-create the Codex home so `codex login` works on first use; the student's
# own sign-in writes credentials here, never into the repository.
RUN mkdir -p /home/node/.codex && chown node:node /home/node/.codex

# Gemini CLI settings live in ~/.gemini. The local runner mounts a per-student
# volume here; on first mount Docker copies this directory into the volume, so
# every student starts with telemetry and usage statistics disabled.
RUN mkdir -p /home/node/.gemini \
    && printf '%s\n' \
        '{' \
        '  "telemetry": {' \
        '    "enabled": false' \
        '  },' \
        '  "privacy": {' \
        '    "usageStatisticsEnabled": false' \
        '  }' \
        '}' > /home/node/.gemini/settings.json \
    && chown -R node:node /home/node/.gemini

# Durable-session entrypoint for the local per-student containers (see
# docs/LOCAL_AGENT_HOSTING.md). tmux keeps a running agent alive when a
# terminal disconnects, and both CLIs load their cached credentials from the
# per-student volumes without asking for a new login.
COPY agent-entrypoint.sh /usr/local/bin/
RUN chmod 0755 /usr/local/bin/agent-entrypoint.sh

# Never let an agent open a browser inside the container: there is no display,
# and any URL is printed for the student to open on their own laptop. The
# wrappers shadow xdg-open and sensible-browser, which the base image ships.
RUN printf '%s\n' \
        '#!/bin/sh' \
        'echo "No browser in this container. Open this URL on your own laptop:" "$@" >&2' \
        'exit 0' > /usr/local/bin/xdg-open \
    && cp /usr/local/bin/xdg-open /usr/local/bin/sensible-browser \
    && chmod 0755 /usr/local/bin/xdg-open /usr/local/bin/sensible-browser

# Restore the non-root default user the base image defines.
USER node