# Local multi-student agent image for the organizer laptop deployment.
#
# One read-only image is shared by every student container; only the per-student
# named volume (mounted at /home/node/.gemini) holds writable agent state. The
# base image is the same one the participant Codespace uses so the local and
# Codespace experiences stay aligned.
FROM mcr.microsoft.com/devcontainers/typescript-node:22-bookworm

USER root

# Pinned like the Codespace definition; bump deliberately, never float.
RUN npm install -g @google/gemini-cli@0.72.0

# Gemini CLI user settings live in /home/node/.gemini. On first mount of an
# empty named volume Docker copies this directory into the volume, so every
# student starts with telemetry and usage statistics disabled.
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

USER node
ENV GEMINI_TELEMETRY_ENABLED=false \
    NO_BROWSER=true
WORKDIR /workspace

CMD ["bash"]
