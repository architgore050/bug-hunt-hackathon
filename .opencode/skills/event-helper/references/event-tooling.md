# Event-day tooling (upstream scripts)

These scripts landed upstream and are the supported event-day tools. Hand them to a subagent; read only the subagent's terse report.

## Registration import (Excel)

`scripts/import_registrations.py` turns the Google Forms `.xlsx` export into event teams, passwordless participant accounts, and memberships.

```bash
# no database, no API: parse and report anomalies
backend/.venv/bin/python scripts/import_registrations.py convert "Fall-Back registration form (Responses).xlsx"

# dry run against the staff API (no writes)
BUGHUNT_STAFF_PASSWORD=... backend/.venv/bin/python scripts/import_registrations.py preview \
  --base-url http://127.0.0.1:15174 --event-id <uuid> --email organizer@example.com "form.xlsx"

# apply (one transaction, idempotent, re-checks the file sha256)
BUGHUNT_STAFF_PASSWORD=... backend/.venv/bin/python scripts/import_registrations.py commit \
  --base-url http://127.0.0.1:15174 --event-id <uuid> --email organizer@example.com "form.xlsx"
```

Rules: always `convert` and `preview` first; compare team/member counts against the registration sheet; never paste participant names or emails into the orchestrator's reply beyond aggregate counts. The API endpoints are `POST /admin/events/{event_id}/registration-import/{preview|commit}`.

## Student agent containers

`scripts/run_agent_containers.py` provisions isolated per-student coding-agent containers on the organizer host (offline venue). Each student gets private Codex/Gemini home volumes, a private network, memory/CPU/PID caps, dropped capabilities and no shared volumes. The runner never handles student credentials.

```bash
docker build -t fallback-agent:latest codespace/
python3 scripts/run_agent_containers.py budget --students 35 --memory 640m   # plan RAM first
python3 scripts/run_agent_containers.py start --students 35 --image fallback-agent:latest --repo /tmp/marina-codespace-a
python3 scripts/run_agent_containers.py status --students 35
python3 scripts/run_agent_containers.py stop --students 35           # keeps volumes
python3 scripts/run_agent_containers.py stop --students 35 --purge   # deletes them
```

Rules: run `budget` before `start` and report the total memory against the laptop's available RAM; never `--purge` without the user's explicit approval; read `docs/LOCAL_AGENT_HOSTING.md` for the shared-IP risks.

## Full event rehearsal

`scripts/full_event_rehearsal.py` drives the running compose deployment end to end (fresh 15-minute event, four-level flow, admin surface, evaluation, deadline auto-submit, execution plane, frontend proxy contract). Use it before the event and after any deployment change that could affect the flow.

```bash
backend/.venv/bin/python scripts/full_event_rehearsal.py --reset
```

## Where the docs live

- `docs/LOCAL_AGENT_HOSTING.md`: agent container RAM budget and shared-IP risks.
- `docs/EVENT_OPERATIONS_PLAYBOOK.md`: organizer runbook.
- `docs/EVENT_DEPLOYMENT_LAPTOP_TUNNEL.md`: this deployment's topology (when the docs PR is merged).
