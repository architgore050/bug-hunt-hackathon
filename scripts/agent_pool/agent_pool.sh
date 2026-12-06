#!/usr/bin/env bash
# Local multi-student agent pool for one organizer laptop.
#
# Every student gets one container with:
#   - its own named volume at /home/node/.gemini (settings, OAuth credential,
#     chat sessions, checkpoints and shell history; survives restarts),
#   - its own workspace bind mount,
#   - its own home directory, /tmp and network namespace (no shared home, no
#     shared database file, no container-runtime socket),
#   - unique host ports for the challenge app, reachable from the student's own
#     laptop over the LAN,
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
#   agent_pool.sh ports [COUNT]        # student -> unique host port URLs
#   agent_pool.sh app STUDENT [node|fastapi]
#   agent_pool.sh agent STUDENT       # durable tmux session running gemini
#   agent_pool.sh attach STUDENT [agent|app]
#   agent_pool.sh sessions STUDENT
#   agent_pool.sh signin STUDENT      # same CLI, with sign-in guidance
#   agent_pool.sh shell STUDENT       # extra terminals are independent execs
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
#   AGENT_USER             container user, default vscode (uid 1000)
#   AGENT_MEMORY_LIMIT     per-container memory cap, default 512m
#   AGENT_CPUS             per-container CPU cap, default 1
#   AGENT_STUDENTS         default count, 35
#   AGENT_APP_A_PORT_BASE  first host port for the Node app (4173), default 41000
#   AGENT_APP_B_PORT_BASE  first host port for the FastAPI app (8081), default 42000
#   AGENT_BIND_ADDR        host address for app ports, default 0.0.0.0 (LAN)
#   AGENT_LAN_IP           organizer laptop LAN IP shown in links; auto-detected
#   AGENT_SETTLE_SECONDS   wait after starting the CLI before measuring, default 8
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

IMAGE="${AGENT_IMAGE:-bughunt-agent:local}"
PREFIX="${AGENT_PREFIX:-bughunt-agent}"
STATE_PREFIX="${AGENT_STATE_PREFIX:-bughunt-agent-state}"
WORKSPACES_ROOT="${AGENT_WORKSPACES_ROOT:-$HOME/bughunt-agent-workspaces}"
AGENT_USER="${AGENT_USER:-vscode}"
AGENT_HOME="${AGENT_HOME:-/home/${AGENT_USER}}"
MEMORY_LIMIT="${AGENT_MEMORY_LIMIT:-512m}"
CPUS="${AGENT_CPUS:-1}"
STUDENTS="${AGENT_STUDENTS:-35}"
APP_A_PORT_BASE="${AGENT_APP_A_PORT_BASE:-41000}"
APP_B_PORT_BASE="${AGENT_APP_B_PORT_BASE:-42000}"
BIND_ADDR="${AGENT_BIND_ADDR:-0.0.0.0}"
SETTLE_SECONDS="${AGENT_SETTLE_SECONDS:-8}"
LABEL="bughunt.agent.pool=true"

student_id() { printf '%02d' "$1"; }
container_name() { printf '%s-%s' "$PREFIX" "$(student_id "$1")"; }
volume_name() { printf '%s-%s' "$STATE_PREFIX" "$(student_id "$1")"; }
workspace_dir() { printf '%s/student-%s' "$WORKSPACES_ROOT" "$(student_id "$1")"; }
host_port_a() { printf '%d' "$((APP_A_PORT_BASE + $1 - 1))"; }
host_port_b() { printf '%d' "$((APP_B_PORT_BASE + $1 - 1))"; }

lan_ip() {
  if [ -n "${AGENT_LAN_IP:-}" ]; then printf '%s\n' "$AGENT_LAN_IP"; return; fi
  local detected
  detected="$(ip route get 1.1.1.1 2>/dev/null \
    | awk '{for (i = 1; i <= NF; i++) if ($i == "src") {print $(i + 1); exit}}' || true)"
  if [ -z "$detected" ]; then
    detected="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
  fi
  printf '%s\n' "${detected:-127.0.0.1}"
}

require_student() {
  case "${1:-}" in
    ''|*[!0-9]*) echo "STUDENT must be a 1-based number" >&2; exit 2 ;;
  esac
  if [ "$1" -lt 1 ] || [ "$1" -gt "$STUDENTS" ]; then
    echo "STUDENT must be between 1 and $STUDENTS" >&2
    exit 2
  fi
}

port_in_use() {
  local port="$1"
  if command -v ss >/dev/null 2>&1; then
    ss -ltn 2>/dev/null | awk 'NR > 1 {print $4}' | grep -qE "[:.]${port}$"
  else
    echo "ss is required to check host port availability" >&2
    exit 2
  fi
}

check_ports_free() {
  local count="$1" i port
  for i in $(seq 1 "$count"); do
    for port in "$(host_port_a "$i")" "$(host_port_b "$i")"; do
      if port_in_use "$port"; then
        echo "host port $port is already in use; free it or change" >&2
        echo "AGENT_APP_A_PORT_BASE / AGENT_APP_B_PORT_BASE" >&2
        exit 2
      fi
    done
  done
}

cmd_build() {
  docker build -t "$IMAGE" "$SCRIPT_DIR"
}

cmd_start() {
  local count="${1:-}" i name volume workspace
  if [ -z "$count" ]; then count="$STUDENTS"; fi
  if [ "$count" -lt 1 ]; then echo "COUNT must be >= 1" >&2; exit 2; fi
  check_ports_free "$count"
  for i in $(seq 1 "$count"); do
    name="$(container_name "$i")"
    volume="$(volume_name "$i")"
    workspace="$(workspace_dir "$i")"
    if docker container inspect "$name" >/dev/null 2>&1; then
      echo "skip $name (already exists)"
      continue
    fi
    docker volume create "$volume" >/dev/null
    mkdir -p "$workspace"
    # Deliberately no --privileged, no host network, no docker socket mount,
    # and no shared volume: the only writable state is this student's volume.
    # App ports are published on unique host ports so every student can run
    # the app at the same time on the same host IP.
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
      --user "$AGENT_USER" \
      -e HOME="$AGENT_HOME" \
      -e NO_BROWSER=true \
      -e BROWSER=/bin/true \
      -e GEMINI_TELEMETRY_ENABLED=false \
      -e MARINA_HOST=0.0.0.0 \
      -p "${BIND_ADDR}:$(host_port_a "$i"):4173" \
      -p "${BIND_ADDR}:$(host_port_b "$i"):8081" \
      -v "$volume:${AGENT_HOME}/.gemini" \
      -v "$workspace:/workspace" \
      "$IMAGE" sleep infinity >/dev/null
    echo "started $name (volume $volume, workspace $workspace, app ports $(host_port_a "$i")/$(host_port_b "$i"))"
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
    --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'
  echo
  echo "student state volumes:"
  docker volume ls --filter "name=^${STATE_PREFIX}-" --format 'table {{.Name}}'
}

cmd_ports() {
  local count="${1:-$STUDENTS}" ip i
  if [ "$count" -lt 1 ] || [ "$count" -gt "$STUDENTS" ]; then
    echo "COUNT must be between 1 and $STUDENTS" >&2
    exit 2
  fi
  ip="$(lan_ip)"
  printf '%-8s %-32s %-32s\n' student "Node app (container 4173)" "FastAPI app (container 8081)"
  for i in $(seq 1 "$count"); do
    printf '%-8s %-32s %-32s\n' "$(student_id "$i")" \
      "http://${ip}:$(host_port_a "$i")/" \
      "http://${ip}:$(host_port_b "$i")/"
  done
  echo
  echo "Open these on the STUDENT's own laptop, not on the organizer host."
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

running_container() {
  local student="$1" name
  require_student "$student"
  name="$(container_name "$student")"
  if ! docker container inspect -f '{{.State.Running}}' "$name" 2>/dev/null | grep -q true; then
    echo "$name is not running; start the pool first" >&2
    exit 2
  fi
  printf '%s\n' "$name"
}

app_command() {
  local student="$1" variant="${2:-auto}" workspace
  workspace="$(workspace_dir "$student")"
  if [ "$variant" = auto ]; then
    if [ -f "$workspace/package.json" ]; then variant=node
    elif [ -f "$workspace/main.py" ] || [ -f "$workspace/requirements.txt" ]; then variant=fastapi
    else
      echo "cannot detect the app variant in $workspace; pass node or fastapi" >&2
      exit 2
    fi
  fi
  case "$variant" in
    node) echo "npm start" ;;
    fastapi)
      echo "python -m venv .venv 2>/dev/null; .venv/bin/pip install -q -r requirements.txt; exec .venv/bin/python -m uvicorn main:app --host 0.0.0.0 --port 8081"
      ;;
    *) echo "variant must be node or fastapi" >&2; exit 2 ;;
  esac
}

tmux_run() {
  # Run a command in a durable tmux session. With a terminal, attach to it;
  # without one (scripts, this verification harness), start it detached.
  local name="$1" session="$2" command="$3"
  if [ -t 0 ] && [ -t 1 ]; then
    docker exec -it "$name" tmux new-session -A -s "$session" "$command"
  else
    docker exec -d "$name" tmux new-session -A -d -s "$session" "$command"
    echo "session '$session' started detached; attach with: $0 attach <student> $session"
  fi
}

cmd_app() {
  local student="$1" variant="${2:-auto}" name command
  name="$(running_container "$student")"
  command="$(app_command "$student" "$variant")"
  echo "student $student app: $command"
  echo "open http://$(lan_ip):$(host_port_a "$student")/ (Node) or http://$(lan_ip):$(host_port_b "$student")/ (FastAPI) on your own laptop"
  # tmux keeps the app alive if the terminal closes; -A re-attaches.
  tmux_run "$name" app "$command"
}

cmd_agent() {
  local student="$1" name
  name="$(running_container "$student")"
  # tmux keeps the agent alive when the terminal closes or the student
  # disconnects; -A re-attaches to the running session. When the CLI exits,
  # the session ends, and the next call starts it again from the cached
  # credentials in this student's volume.
  tmux_run "$name" agent gemini
}

cmd_signin() {
  local student="$1"
  echo "Sign in as student $student. The CLI prints a URL; open it in THIS"
  echo "student's own browser profile and paste the authorization code back."
  echo "Never copy ~/.gemini credentials between students."
  cmd_agent "$student"
}

cmd_attach() {
  local student="$1" session="${2:-agent}" name
  name="$(running_container "$student")"
  docker exec -it "$name" tmux attach -t "$session"
}

cmd_sessions() {
  local student="$1" name
  name="$(running_container "$student")"
  docker exec "$name" tmux ls
}

cmd_shell() {
  local student="$1" name
  name="$(running_container "$student")"
  docker exec -it "$name" bash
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
  local counts=("$@") i n name used limit total max avg per_cap host_total ids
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
  ports) cmd_ports "${2:-}" ;;
  app) cmd_app "${2:-}" "${3:-auto}" ;;
  agent) cmd_agent "${2:-}" ;;
  attach) cmd_attach "${2:-}" "${3:-agent}" ;;
  sessions) cmd_sessions "${2:-}" ;;
  signin) cmd_signin "${2:-}" ;;
  shell) cmd_shell "${2:-}" ;;
  measure) shift; cmd_measure "$@" ;;
  stop) cmd_stop ;;
  destroy) cmd_destroy "${2:-}" ;;
  *) sed -n '2,52p' "$0"; exit 2 ;;
esac
