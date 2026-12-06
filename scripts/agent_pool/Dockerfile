# Local multi-student agent image for the organizer laptop deployment.
#
# One read-only image is shared by every student container; only the per-student
# named volume (mounted at /home/vscode/.gemini) holds writable agent state.
#
# The base is the same Python 3.12 devcontainer the FastAPI challenge and the
# Codespace variant use, so both challenge variants run in their declared
# runtime. Node 22 is added for the Gemini CLI, which is the same pairing the
# Codespace gets from the node devcontainer feature.
FROM mcr.microsoft.com/devcontainers/python:3.12

USER root

# Node 22 from NodeSource for the Gemini CLI. tmux keeps the agent and the
# challenge app alive after a terminal closes or a student disconnects.
RUN curl -fsSL https://deb.nodesource.com/setup_22.x -o /tmp/nodesource_setup.sh \
    && bash /tmp/nodesource_setup.sh \
    && apt-get install -y --no-install-recommends nodejs tmux \
    && rm -rf /var/lib/apt/lists/* /tmp/nodesource_setup.sh

# Pinned like the Codespace definition; bump deliberately, never float.
RUN npm install -g @google/gemini-cli@0.72.0

# Gemini CLI user settings live in /home/vscode/.gemini. On first mount of an
# empty named volume Docker copies this directory into the volume, so every
# student starts with telemetry and usage statistics disabled.
RUN mkdir -p /home/vscode/.gemini \
    && printf '%s\n' \
       '{' \
       '  "telemetry": {' \
       '    "enabled": false' \
       '  },' \
       '  "privacy": {' \
       '    "usageStatisticsEnabled": false' \
       '  }' \
       '}' > /home/vscode/.gemini/settings.json \
    && chown -R vscode:vscode /home/vscode/.gemini

USER vscode
# NO_BROWSER makes Gemini CLI print the authorization URL and ask for the code
# instead of launching a browser; BROWSER=/bin/true makes any other tool that
# honors $BROWSER a no-op. Neither can reach the organizer's desktop.
ENV GEMINI_TELEMETRY_ENABLED=false \
    NO_BROWSER=true \
    BROWSER=/bin/true
WORKDIR /workspace

CMD ["bash"]
