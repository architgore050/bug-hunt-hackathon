# Devcontainer image for the Marina challenge with the optional Aider agent.
#
# Node 22 is the application runtime (see package.json "engines").
# Python and Aider are added for participants who opt into the coding agent.
#
# No secret is baked into this image. Participants supply their own free-tier
# API key at runtime; see CODESPACE.md and setup-aider-key.sh.

FROM mcr.microsoft.com/devcontainers/typescript-node:1-22-bookworm

USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        python3 \
        python3-pip \
        python3-venv \
        pipx \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

USER node
# Install Aider in its own isolated environment (pipx) and put the launcher on
# PATH for every shell, including non-interactive ones. Pinned so the model
# names in setup-aider-key.sh stay valid across rebuilds; bump both together.
RUN pipx install aider-chat==0.86.2 \
    && pipx ensurepath
ENV PATH="/home/node/.local/bin:${PATH}"