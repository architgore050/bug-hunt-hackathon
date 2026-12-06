# Event state file template

Keep at `logs/event-helper-state.md` (gitignored). Rewrite it after every completed task. Keep it under 60 lines: it is the orchestrator's memory, not a log.

```markdown
# Event state (updated: <timestamp>)

## Event
- Name: Fall Back (Bug Hunt CTF)
- Event id: <uuid>
- Status: <configured|ready|live|closed|finalized>
- Participant base: http://127.0.0.1:18100
- Staff base: http://127.0.0.1:15174/v1

## Stages
| Level | Stage id | Status | Ends at | Notes |
|---|---|---|---|---|
| 1 | <uuid> | <active> | <iso> | |
| 2 | <uuid> | <armed> | <iso> | |
| 3 | <uuid> | <draft> | <iso> | |
| 4 | <uuid> | <draft> | <iso> | |

## Public URLs (ephemeral quick tunnels)
- Pages frontend: <url>
- API tunnel: <url>  (file: logs/quick-tunnel.url)
- Participant SPA tunnel: <url>  (file: logs/sdchackathon-participant.url)
- Staff SPA tunnel: <url>  (file: logs/sdchackathon-staff.url)

## Open incidents / decisions
| # | Ask | Decision | Evidence | Status |
|---|---|---|---|---|
| 1 | | | | |

## Credentials
- Env file: logs/env.event.local (gitignored, mode 600). Never copy values here.
- Organizer account: <email only>

## Pending
- [ ] <task>
```

Rules:
- Never store a password, token, or restricted answer in this file.
- Record who asked for a decision and why, so a late replay is not needed.
- When a task is done, move it from Pending to the decision table with one line of evidence.
