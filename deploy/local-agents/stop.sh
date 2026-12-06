#!/usr/bin/env bash
# Stop or remove the per-student agent containers.
#
#   ./stop.sh                 stop every container (state and volumes kept)
#   ./stop.sh --remove        delete every container (volumes kept)
#   ./stop.sh --purge         delete containers AND volumes (destroys chats,
#                             keys and workspaces; asks for confirmation)
#
# --students N limits the action to the first N students.
set -euo pipefail

STUDENTS=35
MODE="stop"

while [ $# -gt 0 ]; do
  case "$1" in
    --students) STUDENTS="$2"; shift 2 ;;
    --remove)   MODE="remove"; shift ;;
    --purge)    MODE="purge"; shift ;;
    -h|--help)  sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [ "$MODE" = "purge" ]; then
  printf 'Purge %s student container(s) and their volumes? Chats and keys are lost. [y/N] ' "$STUDENTS"
  read -r answer
  case "$answer" in
    y|Y|yes|YES) ;;
    *) echo "aborted"; exit 1 ;;
  esac
fi

for i in $(seq 1 "$STUDENTS"); do
  name="marina-agent-$i"
  case "$MODE" in
    stop)   docker stop "$name" >/dev/null 2>&1 || true ;;
    remove) docker rm -f "$name" >/dev/null 2>&1 || true ;;
    purge)
      docker rm -f "$name" >/dev/null 2>&1 || true
      docker volume rm "marina-agent-$i-home" "marina-agent-$i-work" >/dev/null 2>&1 || true
      ;;
  esac
done

echo "[agents] $MODE done for $STUDENTS student(s)"
