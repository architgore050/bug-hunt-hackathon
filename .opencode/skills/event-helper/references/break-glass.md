# Break-glass operations

God mode is authorized for the event. This reference is the map, not a permission list.

## Snapshot first

Every destructive change starts with a snapshot and ends with a rollback command recorded in the state file.

```bash
# database (event stack, owner pgadmin)
.opencode/skills/event-helper/scripts/event-db.sh --snapshot /tmp/pre-<task>.dump

# code
git tag pre-<task> && git branch backup/pre-<task>

# files
cp -a <path> /tmp/pre-<task>-$(basename <path>)
```

Restore (destructive, overwrites data; stop `api` and `worker` first to avoid write conflicts):

```bash
docker compose -p bughunt-event --env-file logs/env.event.local exec -T postgres \
  psql -U pgadmin -d bughunt -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='bughunt' AND pid <> pg_backend_pid();"
.opencode/skills/event-helper/scripts/event-db.sh --restore /tmp/pre-<task>.dump
docker compose -p bughunt-event --env-file logs/env.event.local up -d api worker
```

## Database access

`scripts/event-db.sh` targets the event compose stack by default (project `bughunt-event`, service `postgres`, owner `pgadmin`, database `bughunt`).

```bash
scripts/event-db.sh "SELECT level_no, node FROM app.participant_pointers WHERE user_id = CAST('<uuid>' AS uuid);"
scripts/event-db.sh --file /tmp/query.sql
scripts/event-db.sh --snapshot /tmp/pre.dump
scripts/event-db.sh --restore /tmp/pre.dump
```

For the dev cluster: `EVENT_PGHOST=127.0.0.1 EVENT_PGPORT=5434 scripts/event-db.sh "..."`.

## Table map

| Table | What it holds | Danger |
|---|---|---|
| `app.events` | event row, status, config JSON | status changes bypass readiness if edited directly |
| `app.stages` | level stages: `ordinal`, `status`, `starts_at`, `ends_at` | wrong `ends_at` freezes or extends a level |
| `app.participant_pointers` | current `level_no`, `node` per user | the gate reads this; wrong values strand a team |
| `app.participant_progress` | per-level status (`locked`, `available`, `in_progress`, `submitted`, `done`) | inconsistent with the pointer |
| `app.team_repo_choices` | repo lock per team | unlocking late changes what participants can do |
| `app.submissions` | submissions | do not edit; use rescore/adjustment |
| `app.level_ticket_results` | per-ticket L3/L4 outcomes | first-outcome-final |
| `app.score_ledger_entries` | score ledger | APPEND-ONLY; use reversal/adjustment |
| `app.judging_*`, `app.execution_*` | execution plane | prefer requeue/cancel endpoints |
| `app.jobs` | durable job queue | prefer `/admin/jobs/{job_id}/requeue` |
| `audit.entries` | hash-chained audit | APPEND-ONLY; rewriting breaks verification |
| `gt.gt_bugs`, `gt.gt_locations`, `gt.gt_flags` | ground truth | leaks answers if exposed; prefer admin GT endpoints |

## Skip, rewind or unstick a level

Preferred: use the flow service inside the backend container so monotonicity and progress rows stay consistent.

```python
# run inside backend/ with the event env: backend/.venv/bin/python -
from app.db import app_session
from app import flow

EVENT = "<event-uuid>"
USER = "<user-uuid>"
TARGET = 3          # level to land on
NODE = "exec"       # explain | exec

with app_session() as s:
    flow.init_participant_flow(s, EVENT, USER)          # idempotent
    for n in range(1, TARGET):
        flow.set_level_status(s, EVENT, USER, n, "submitted")
    flow.set_level_status(s, EVENT, USER, TARGET, "in_progress")
    flow.advance_pointer(s, EVENT, USER, TARGET, NODE)  # forward only
    s.commit()
```

- `advance_pointer` refuses to move backward. For a rewind, snapshot and update directly:

```sql
UPDATE app.participant_pointers
SET level_no = 2, node = 'explain', updated_at = now()
WHERE event_id = CAST('<event>' AS uuid) AND user_id = CAST('<user>' AS uuid);
```

- The target stage must be `active`, else the workspace gate blocks entry:

```sql
SELECT ordinal, status, starts_at, ends_at FROM app.stages
WHERE event_id = CAST('<event>' AS uuid) AND kind = 'level' ORDER BY ordinal;
```

- Verify as the participant: `GET /v1/levels` on the participant base shows `pointer` and per-level `status`/`participant_status`.

## Emergency code change

1. `git checkout main && git pull` (or a branch if there is time).
2. Smallest fix, targeted tests, then the broader gate if time allows.
3. Merge to `main` (standing authorization), rebuild: `docker compose -p bughunt-event ... build api` then `up -d --wait`.
4. Verify: `/health`, one participant login, one end-to-end flow, `/admin/audit/verify`.
5. Record the commit, the reason, and the revert command (`git revert <sha>`).

## Deployment control

- Event stack: `docker compose -p bughunt-event --env-file logs/env.event.local -f docker-compose.yml -f logs/compose.event.override.yml <ps|up|down|restart|logs> [service]`.
- Never `down -v` (drops the database) unless the organizer explicitly wants a reset, and then only after a snapshot.
- Quick tunnels: restart the process, update `logs/*.url`, update the Pages `BACKEND_ORIGIN`, verify `/health` from an external network if the laptop's TLS quirk blocks local checks.

## Event reset

Full reset (wipes submissions, scores, workspaces, GT):

```bash
# 1. snapshot
.opencode/skills/event-helper/scripts/event-db.sh --snapshot /tmp/pre-reset.dump

# 2. stop writers, keep postgres
docker compose -p bughunt-event --env-file logs/env.event.local \
  -f docker-compose.yml -f logs/compose.event.override.yml stop api staff-api worker

# 3. reseed (documented procedure in logs/EVENT_DEPLOY_RUNBOOK_DRAFT.md):
#    run seed.py --reset against the event DB with ENVIRONMENT=development,
#    ALLOW_DEV_SEED=1 and ALLOW_DEV_RESET=1, DATABASE_URL_* pointing at postgres.

# 4. start and verify
docker compose -p bughunt-event --env-file logs/env.event.local \
  -f docker-compose.yml -f logs/compose.event.override.yml up -d --wait
curl -fsS http://127.0.0.1:18100/health
```

Verify after: participant login, organizer login, one Level 3 workspace open, and `/admin/audit/verify` intact.

Never `down -v` unless the organizer explicitly wants the database destroyed.

## Record it

Add to `logs/event-helper-state.md`:

```
- <time> <what changed>; why: <reason>; evidence: <one line>; rollback: <command>
```
