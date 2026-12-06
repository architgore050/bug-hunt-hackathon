# Local agent containers

One Aider container per student on the organizer's laptop, with a non-root
SSH server so students connect from their own devices on the venue LAN.

```bash
docker build -t marina-aider:local challenge-app/.devcontainer
docker build -t marina-agent-local deploy/local-agents
./launch.sh --students 35
```

Each student gets an isolated home volume, workspace volume, SSH key and
provider key, plus two unique host ports (SSH and the challenge app). Inside
the container: `agent` (durable tmux Aider session), `app-start` / `app-stop` /
`app-status` / `app-logs` (challenge app in its own tmux session), `app-url`
and `ports`. See `docs/LOCAL_AGENT_CONTAINERS.md` for the port map, the
isolation model, the measured RAM budget for 35 containers, and the
shared-public-IP provider risks.

`stop.sh` stops containers (state kept), `--remove` deletes them (volumes
kept), `--purge` destroys containers and volumes.
