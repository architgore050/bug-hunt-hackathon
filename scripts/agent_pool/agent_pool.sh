#!/usr/bin/env bash
# Local multi-student agent pool for one organizer laptop.
#
# Every student gets one container with:
#   - its own named volume at /home/node/.gemini (settings, OAuth credential,
#     chat sessions, checkpoints and shell history; survives restarts),
#   - its own workspace bind mount,
#   - its own home directory, /tmp and network namespace (no shared home, no
#     shared database file, no container-runtime socket),
#   - a hard memory cap and CPU/pids limits.
#
# The read-only image layers are shared by all containers (they are not
# per-student memory); only each container's own processes and writable state
# count against its cap.
#
# Usage:
#   agent_pool.sh build
#   agent_pool.sh start [COUNT]        # default 35
#   agent_pool.sh status
#   agent_pool.sh signin STUDENT       # 1-based student number (NO_BROWSER flow)
#   agent_pool.sh agent STUDENT        # start the CLI for that student
#   agent_pool.sh shell STUDENT        # shell inside that student's container
#   agent_pool.sh measure [COUNTS...]  # default "1 5 10"; prints docker stats
#   agent_pool.sh stop                # stop and remove containers, keep volumes
#   agent_pool.sh destroy --yes       # remove containers AND student volumes
#
# Configuration (environment):
#   AGENT_IMAGE            image tag, default bughunt-agent:local
#   AGENT_PREFIX           container name prefix, default bughunt-agent
#   AGENT_STATE_PREFIX     volume name prefix, default bughunt-agent-state
#   AGENT_WORKSPACES_ROOT  per-student workspace root, default
#                          $HOME/bughunt-agent-workspaces
#   AGENT_MEMORY_LIMIT     per-container memory cap, default 512m
#   AGENT_CPUS             per-container CPU cap, default 1
#   AGENT_STUDENTS         default count, 35
#   AGENT_SETTLE_SECONDS   wait after starting the CLI before measuring, default 8
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

IMAGE="${AGENT_IMAGE:-bughunt-agent:local}"
PREFIX="${AGENT_PREFIX:-bughunt-agent}"
STATE_PREFIX="${AGENT_STATE_PREFIX:-bughunt-agent-state}"
WORKSPACES_ROOT="${AGENT_WORKSPACES_ROOT:-$HOME/bughunt-agent-workspaces}"
MEMORY_LIMIT="${AGENT_MEMORY_LIMIT:-512m}"
CPUS="${AGENT_CPUS:-1}"
STUDENTS="${AGENT_STUDENTS:-35}"
SETTLE_SECONDS="${AGENT_SETTLE_SECONDS:-8}"
LABEL="bughunt.agent.pool=true"

student_id() { printf '%02d' "$1"; }
container_name() { printf '%s-%s' "$PREFIX" "$(student_id "$1")"; }
volume_name() { printf '%s-%s' "$STATE_PREFIX" "$(student_id "$1")"; }

require_student() {
  case "${1:-}" in
    ''|*[!0-9]*) echo "STUDENT must be a 1-based number" >&2; exit 2 ;;
  esac
  if [ "$1" -lt 1 ] || [ "$1" -gt "$STUDENTS" ]; then
    echo "STUDENT must be between 1 and $STUDENTS" >&2
    exit 2
  fi
}

cmd_build() {
  docker build -t "$IMAGE" "$SCRIPT_DIR"
}

cmd_start() {
  local count="${1:-}" i name volume workspace
  if [ -z "$count" ]; then count="$STUDENTS"; fi
  if [ "$count" -lt 1 ]; then echo "COUNT must be >= 1" >&2; exit 2; fi
  for i in $(seq 1 "$count"); do
    name="$(container_name "$i")"
    volume="$(volume_name "$i")"
    workspace="$WORKSPACES_ROOT/student-$(student_id "$i")"
    if docker container inspect "$name" >/dev/null 2>&1; then
      echo "skip $name (already exists)"
      continue
    fi
    docker volume create "$volume" >/dev/null
    mkdir -p "$workspace"
    # Deliberately no --privileged, no host network, no docker socket mount,
    # and no shared volume: the only writable state is this student's volume.
    docker run -d --name "$name" \
      --label "$LABEL" \
      --hostname "$name" \
      --init \
      --memory "$MEMORY_LIMIT" \
      --memory-swap "$MEMORY_LIMIT" \
      --cpus "$CPUS" \
      --pids-limit 256 \
      --security-opt no-new-privileges \
      --tmpfs /tmp:rw,nosuid,nodev,size=256m \
      -e NO_BROWSER=true \
      -e GEMINI_TELEMETRY_ENABLED=false \
      -v "$volume:/home/node/.gemini" \
      -v "$workspace:/workspace" \
      "$IMAGE" sleep infinity >/dev/null
    echo "started $name (volume $volume, workspace $workspace)"
  done
}

cmd_pool_ids() {
  docker ps -q --filter "label=$LABEL"
}

cmd_all_pool_ids() {
  docker ps -aq --filter "label=$LABEL"
}

cmd_status() {
  docker ps -a --filter "label=$LABEL" \
    --format 'table {{.Names}}\t{{.Status}}\t{{.Image}}'
  echo
  echo "student state volumes:"
  docker volume ls --filter "name=^${STATE_PREFIX}-" --format 'table {{.Name}}'
}

cmd_stop() {
  local ids
  ids="$(cmd_all_pool_ids)"
  if [ -n "$ids" ]; then
    # shellcheck disable=SC2086
    docker stop $ids >/dev/null 2>&1 || true
    # shellcheck disable=SC2086
    docker rm $ids >/dev/null
  fi
  echo "pool containers stopped and removed; student volumes kept"
}

cmd_destroy() {
  if [ "${1:-}" != "--yes" ]; then
    echo "destroy removes every student volume (chat history and credentials)." >&2
    echo "Re-run with: $0 destroy --yes" >&2
    exit 2
  fi
  cmd_stop
  local volumes
  volumes="$(docker volume ls -q --filter "name=^${STATE_PREFIX}-")"
  if [ -n "$volumes" ]; then
    # shellcheck disable=SC2086
    docker volume rm $volumes >/dev/null
  fi
  echo "student volumes removed"
}

cmd_exec() {
  local mode="$1" student="$2" name
  require_student "$student"
  name="$(container_name "$student")"
  if ! docker container inspect -f '{{.State.Running}}' "$name" 2>/dev/null | grep -q true; then
    echo "$name is not running; start the pool first" >&2
    exit 2
  fi
  case "$mode" in
    signin)
      echo "Sign in as student $student. The CLI prints a URL; open it in this"
      echo "student's own browser profile and paste the authorization code back."
      echo "Never copy ~/.gemini credentials between students."
      docker exec -it "$name" gemini
      ;;
    agent) docker exec -it "$name" gemini ;;
    shell) docker exec -it "$name" bash ;;
  esac
}

mib_from_stats() {
  # "123.4MiB" / "1.2GiB" -> whole MiB
  awk '{
    value = $1 + 0
    if ($1 ~ /GiB/) value *= 1024
    else if ($1 ~ /KiB/) value /= 1024
    printf "%d", value
  }' <<<"$1"
}

mib_from_size() {
  # Docker size string ("512m", "1g", "512MiB") -> MiB
  awk '{
    value = $1 + 0
    if ($1 ~ /[gG]i?[bB]?$/) value *= 1024
    printf "%d", value
  }' <<<"$1"
}

cmd_measure() {
  local counts=("$@") i n name used limit total max avg per_cap host_total
  if [ "${#counts[@]}" -eq 0 ]; then counts=(1 5 10); fi
  host_total="$(awk '/MemTotal/ {printf "%d", $2 / 1024}' /proc/meminfo)"
  echo "host MemTotal: ${host_total} MiB"
  echo "per-container cap: ${MEMORY_LIMIT}, cpus: ${CPUS}"
  echo
  printf '%-6s %-10s %-10s %-10s\n' count total_MiB avg_MiB max_MiB
  for n in "${counts[@]}"; do
    cmd_stop >/dev/null
    cmd_start "$n" >/dev/null
    for i in $(seq 1 "$n"); do
      # Run the real CLI on a pty; with NO_BROWSER it waits at the manual
      # authorization prompt, which is the steady idle footprint of a session.
      docker exec -dit "$(container_name "$i")" gemini >/dev/null 2>&1 || true
    done
    sleep "$SETTLE_SECONDS"
    total=0; max=0
    local ids
    ids="$(cmd_pool_ids)"
    if [ -z "$ids" ]; then echo "no pool containers running" >&2; exit 1; fi
    while read -r name used limit; do
      used="$(mib_from_stats "$used")"
      total=$((total + used))
      if [ "$used" -gt "$max" ]; then max="$used"; fi
    done < <(docker stats --no-stream --format '{{.Name}} {{.MemUsage}}' $ids | sed 's/ \/ / /')
    avg=$((total / n))
    printf '%-6s %-10s %-10s %-10s\n' "$n" "$total" "$avg" "$max"
    cmd_stop >/dev/null
  done
  echo
  per_cap="$(mib_from_size "$MEMORY_LIMIT")"
  echo "worst-case at 35 containers, hard cap: $((35 * per_cap)) MiB"
  echo "budget check: 32768 MiB total minus 35 * cap = $((32768 - 35 * per_cap)) MiB for host OS, apps and platform"
}

case "${1:-}" in
  build) cmd_build ;;
  start) cmd_start "${2:-}" ;;
  status) cmd_status ;;
  signin) cmd_exec signin "${2:-}" ;;
  agent) cmd_exec agent "${2:-}" ;;
  shell) cmd_exec shell "${2:-}" ;;
  measure) shift; cmd_measure "$@" ;;
  stop) cmd_stop ;;
  destroy) cmd_destroy "${2:-}" ;;
  *) sed -n '2,40p' "$0"; exit 2 ;;
esac
