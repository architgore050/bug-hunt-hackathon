# Local multi-student agent container: the participant Aider image plus a
# non-root SSH server. One container per student on the organizer's laptop.
#
# Build the base image first (the launcher does this for you):
#   docker build -t marina-aider:local challenge-app/.devcontainer
#   docker build -t marina-agent-local deploy/local-agents
#
# The container runs as the unprivileged "node" user. sshd listens on 2222,
# key-only, and can only authenticate as that same user, so it needs no root,
# no capabilities and no privileged mode.

ARG BASE_IMAGE=marina-aider:local
FROM ${BASE_IMAGE}

USER root

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        openssh-server \
        tmux \
        rsync \
    && rm -rf /var/lib/apt/lists/*

# Aider outside the student's home volume: the volume owns /home/node, so the
# pipx install that lives there in the base image would be hidden at runtime.
# Same pinned version as the Codespace image.
ENV PIPX_HOME=/opt/pipx \
    PIPX_BIN_DIR=/usr/local/bin
RUN pipx install aider-chat==0.86.2

# Shell skeleton copied into each new home volume on first start.
RUN mkdir -p /opt/home-skel \
    && cp -a /home/node/.bashrc /home/node/.profile /opt/home-skel/ 2>/dev/null || true

# Aider now lives in /usr/local. Drop the per-user copy so a fresh home volume
# does not inherit a second (large) install through Docker's volume copy-up.
RUN rm -rf /home/node/.local

# Interactive SSH sessions start in the challenge workspace.
RUN printf '\n# Start in the challenge workspace when it exists.\n[ -d /workspaces ] && cd /workspaces\n' >> /etc/bash.bashrc

COPY sshd_config /etc/ssh/sshd_config_student
COPY entrypoint.sh /usr/local/bin/student-entrypoint
RUN chmod 0755 /usr/local/bin/student-entrypoint

USER node
WORKDIR /workspaces

EXPOSE 2222
ENTRYPOINT ["/usr/local/bin/student-entrypoint"]
