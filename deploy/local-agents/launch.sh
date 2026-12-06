#!/usr/bin/env bash
# Launch N isolated per-student agent containers on this machine.
#
# Each student gets a container with:
#   - its own home volume (Aider config, chat history in the workspace, keys)
#   - its own workspace volume (a copy of the challenge tree)
#   - a memory cap, a CPU cap, a PID cap, all capabilities dropped
#   - its own SSH port and keypair, on a network with inter-container
#     communication disabled
#   - its own host port for the challenge app (4173 in the container), so
#     every student can run the app at the same time without a collision
#
# Nothing is shared between students: no home directory, no database file,
# no socket, no credential store.
#
# Usage:
#   ./launch.sh                       # 35 students: SSH 2201-2235, app 4201-4235
#   ./launch.sh --students 5 --build  # small local test run
#   ./launch.sh --workspace ../challenge-app-injected
#   ./launch.sh --public-host 192.168.1.20   # host students should open
#   ./launch.sh --purge               # destroy containers AND volumes
#
# See docs/LOCAL_AGENT_CONTAINERS.md for the port map, the RAM budget and the
# shared-IP provider risks.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$HERE/../.." && pwd)"

IMAGE_BASE="marina-aider:local"
IMAGE="marina-agent-local"
NETWORK="marina-agents"
STUDENTS=35
BASE_PORT=2200
BASE_APP_PORT=4200
PUBLIC_HOST=""
BIND="0.0.0.0"
MEMORY="512m"
CPUS="1"
PIDS_LIMIT=256
KEYS_DIR="$HERE/students"
WORKSPACE=""
BUILD=0
RECREATE=0
PURGE=0

usage() {
  sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'
}

while [ $# -gt 0 ]; do
  case "$1" in
    --students)   STUDENTS="$2"; shift 2 ;;
    --base-port)  BASE_PORT="$2"; shift 2 ;;
    --base-app-port) BASE_APP_PORT="$2"; shift 2 ;;
    --public-host) PUBLIC_HOST="$2"; shift 2 ;;
    --bind)       BIND="$2"; shift 2 ;;
    --memory)     MEMORY="$2"; shift 2 ;;
    --cpus)       CPUS="$2"; shift 2 ;;
    --keys-dir)   KEYS_DIR="$2"; shift 2 ;;
    --workspace)  WORKSPACE="$2"; shift 2 ;;
    --build)      BUILD=1; shift ;;
    --recreate)   RECREATE=1; shift ;;
    --purge)      PURGE=1; RECREATE=1; shift ;;
    -h|--help)    usage; exit 0 ;;
    *) echo "unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
done

case "$STUDENTS" in
  ''|*[!0-9]*) echo "--students must be a positive integer" >&2; exit 2 ;;
esac
[ "$STUDENTS" -ge 1 ] || { echo "--students must be at least 1" >&2; exit 2; }
for pair in "SSH:$BASE_PORT" "app:$BASE_APP_PORT"; do
  label="${pair%%:*}"; base="${pair#*:}"
  case "$base" in
    ''|*[!0-9]*) echo "the $label base port must be an integer" >&2; exit 2 ;;
  esac
  [ $((base + STUDENTS)) -le 65535 ] || { echo "$label port range exceeds 65535" >&2; exit 2; }
done
if [ "$BASE_PORT" -le $((BASE_APP_PORT + STUDENTS)) ] && [ "$BASE_APP_PORT" -le $((BASE_PORT + STUDENTS)) ]; then
  echo "the SSH and app port ranges overlap; pick different base ports" >&2
  exit 2
fi

if [ -z "$PUBLIC_HOST" ]; then
  PUBLIC_HOST="$(hostname -I 2>/dev/null | awk '{print $1}')"
  [ -n "$PUBLIC_HOST" ] || PUBLIC_HOST="127.0.0.1"
fi

if [ -z "$WORKSPACE" ]; then
  if [ -d "$REPO_ROOT/challenge-app-injected" ]; then
    WORKSPACE="$REPO_ROOT/challenge-app-injected"
  else
    WORKSPACE="$REPO_ROOT/challenge-app"
  fi
fi
[ -d "$WORKSPACE" ] || { echo "workspace not found: $WORKSPACE" >&2; exit 1; }

# The seeded tree needs its dependencies once. Do it on the host so the 35
# containers do not each hit the registry.
if [ ! -d "$WORKSPACE/node_modules" ] && [ -f "$WORKSPACE/package.json" ]; then
  echo "[agents] installing workspace dependencies once (npm ci in $WORKSPACE)"
  (cd "$WORKSPACE" && npm ci --no-audit --no-fund)
fi

if [ "$BUILD" = 1 ] || ! docker image inspect "$IMAGE_BASE" >/dev/null 2>&1; then
  echo "[agents] building $IMAGE_BASE from challenge-app/.devcontainer"
  docker build -t "$IMAGE_BASE" "$REPO_ROOT/challenge-app/.devcontainer"
fi
if [ "$BUILD" = 1 ] || ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
  echo "[agents] building $IMAGE from deploy/local-agents"
  docker build -t "$IMAGE" "$HERE"
fi

# One bridge for all students, with container-to-container traffic disabled:
# every container can reach the model provider, no container can reach another
# student's container.
if ! docker network inspect "$NETWORK" >/dev/null 2>&1; then
  docker network create \
    --opt com.docker.network.bridge.enable_icc=false \
    "$NETWORK" >/dev/null
fi

mkdir -p "$KEYS_DIR"
chmod 700 "$KEYS_DIR"

for i in $(seq 1 "$STUDENTS"); do
  name="marina-agent-$i"
  home="marina-agent-$i-home"
  work="marina-agent-$i-work"
  port=$((BASE_PORT + i))
  app_port=$((BASE_APP_PORT + i))
  keydir="$KEYS_DIR/$i"

  if [ "$RECREATE" = 1 ]; then
    docker rm -f "$name" >/dev/null 2>&1 || true
  fi
  if [ "$PURGE" = 1 ]; then
    docker volume rm "$home" "$work" >/dev/null 2>&1 || true
  fi

  docker volume create "$home" >/dev/null
  docker volume create "$work" >/dev/null

  # Per-student keypair, generated once and never shared.
  if [ ! -f "$keydir/id_ed25519" ]; then
    mkdir -p "$keydir"
    chmod 700 "$keydir"
    ssh-keygen -q -t ed25519 -N '' -C "student-$i@marina" -f "$keydir/id_ed25519"
  fi

  # Inject the public key into this student's home volume only.
  docker run --rm \
    -v "$home:/home/node" -v "$keydir:/keys:ro" \
    --entrypoint bash "$IMAGE" -c \
    'mkdir -p /home/node/.ssh && chmod 700 /home/node/.ssh
     cat /keys/id_ed25519.pub > /home/node/.ssh/authorized_keys
     chmod 600 /home/node/.ssh/authorized_keys'

  # Seed this student's workspace once from the chosen challenge tree. The
  # fresh volume is root-owned, so the helper runs as root and hands the tree
  # back to the student user.
  if [ -z "$(docker run --rm -v "$work:/w" --entrypoint bash "$IMAGE" -c 'ls -A /w 2>/dev/null | head -1')" ]; then
    docker run --rm \
      -v "$work:/w" -v "$WORKSPACE:/src:ro" \
      --user root --entrypoint bash "$IMAGE" -c \
      'tar -C /src --exclude=./data --exclude=./.git -cf - . | tar -C /w -xf - && chown -R node:node /w'
  fi

  if docker container inspect "$name" >/dev/null 2>&1; then
    docker start "$name" >/dev/null
  else
    docker run -d --name "$name" \
      --restart unless-stopped \
      --memory "$MEMORY" --memory-swap "$MEMORY" \
      --cpus "$CPUS" --pids-limit "$PIDS_LIMIT" \
      --cap-drop ALL \
      --security-opt no-new-privileges \
      --network "$NETWORK" \
      -p "$BIND:$port:2222" \
      -p "$BIND:$app_port:4173" \
      -e STUDENT_ID="$i" \
      -e SSH_PORT="$port" \
      -e APP_PORT="$app_port" \
      -e APP_URL="http://$PUBLIC_HOST:$app_port" \
      -e PUBLIC_HOST="$PUBLIC_HOST" \
      -v "$home:/home/node" \
      -v "$work:/workspaces" \
      "$IMAGE" >/dev/null
  fi
done

echo
echo "[agents] $STUDENTS container(s) ready on host $PUBLIC_HOST"
echo "[agents] port map (student: SSH port, app URL):"
printf '  %-8s %-8s %s\n' "student" "ssh" "app"
for i in $(seq 1 "$STUDENTS"); do
  printf '  %-8s %-8s %s\n' "$i" "$((BASE_PORT + i))" "http://$PUBLIC_HOST:$((BASE_APP_PORT + i))/"
done
echo
echo "[agents] keys: $KEYS_DIR/<student>/id_ed25519"
echo "[agents] connect: ssh -i $KEYS_DIR/1/id_ed25519 -p $((BASE_PORT + 1)) node@$PUBLIC_HOST"
echo "[agents] inside the container: 'agent' (durable Aider), 'app-start' (challenge app), 'ports'"
echo "[agents] each student then runs: bash .devcontainer/setup-aider-key.sh <provider>"
echo "[agents] stop: $HERE/stop.sh    purge: $HERE/stop.sh --purge"
