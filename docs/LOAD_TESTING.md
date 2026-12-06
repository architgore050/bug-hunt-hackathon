Status: dev/staging reference as of 2026-12-05. Not a production SLO claim.

# Load Testing (Peak 30-40 Users)

This document explains how to run the peak-load scripts for the Bug Hunt CTF stack. It is for dev/staging validation before an event. Do not run submission bursts against a real live event unless you intend to create real submissions.

## Goal

Validate that the platform handles a peak of about 30 to 40 concurrent participants with acceptable response times.

Targets (D1/dev reference, from `scripts/load_test.py` and ops docs):
- Read endpoints: p95 <= 300 ms (local/dev target)
- Submission acknowledgement: p95 <= 500 ms (local/dev target)
- No 5xx errors during the read phase

Real event capacity depends on host CPU/RAM, DB, network, runner, and Cloudflare tunnel. Measure on the actual deployment.

## Scripts

| Script | Purpose |
| --- | --- |
| `scripts/load_test.py` | Original D1 load test (read-heavy poll + 10-report submission burst). Uses seeded demo participants. |
| `scripts/load_test_peak.py` | Peak test for 30-40 concurrent participant sessions. Simulates real participant polling: `/v1/me`, `/v1/state`, `/v1/levels`, `/v1/levels/{n}/content`, `/v1/levels/{n}/workspace`, `/v1/submissions`, `/v1/team/score`. Optional small submission burst (off by default). |

## Prerequisites

- Backend API running and reachable (local Docker or deployed URL).
- Event data seeded and participants able to log in.
- Python 3.12+ with project deps available (`httpx` is used by the scripts).

For the local Docker stack:

```bash
# API health
curl -sS http://127.0.0.1:8100/health

# If using a local venv
backend/.venv/bin/python scripts/load_test_peak.py --help
```

## Credentials

`scripts/load_test_peak.py` can use:
- `--credentials-json /path/event_credentials_clean.json` (recommended). The JSON format is the one produced during event setup (`admin`, `organizer`, `teams`, `participants` with `email`/`password`).
- Built-in dev defaults (the 20 dev participant accounts created by the event setup script). Only valid for that dev environment.

Example credentials JSON shape:

```json
{
  "participants": [
    {"team": "Falcon", "name": "...", "email": "captain1@example.com", "password": "...", "role": "captain"}
  ]
}
```

## Recommended peak run (30-40 users)

### 1. Read-heavy peak (safe)

This does not create submissions. Run against local or deployed API.

```bash
# 40 concurrent participant sessions, 60 seconds
backend/.venv/bin/python scripts/load_test_peak.py \
  --base http://127.0.0.1:8100 \
  --users 40 \
  --seconds 60 \
  --credentials-json /home/devansh/.opencode/tmp/event_credentials_clean.json
```

For the deployed API (use the current public API origin; on the event stack
that is the API quick tunnel URL, which is ephemeral and must be read from the
running process, or `http://127.0.0.1:18100` on the laptop):

```bash
backend/.venv/bin/python scripts/load_test_peak.py \
  --base https://<api-origin> \
  --users 40 \
  --seconds 60 \
  --credentials-json /home/devansh/.opencode/tmp/event_credentials_clean.json
```

### 2. Mixed run (includes submission burst, dev only)

Only use on a dev/staging event. This sends a small number of level-1 flag submissions.

```bash
backend/.venv/bin/python scripts/load_test_peak.py \
  --base http://127.0.0.1:8100 \
  --users 35 \
  --seconds 60 \
  --credentials-json /home/devansh/.opencode/tmp/event_credentials_clean.json \
  --with-submissions
```

### 3. Original script

```bash
python scripts/load_test.py --base http://127.0.0.1:8100 --users 40 --seconds 60
```

## How to read results

The script prints JSON with a summary per endpoint:

```json
{
  "base": "http://127.0.0.1:8100",
  "users": 40,
  "seconds": 60,
  "summary": {
    "content": {"count": 400, "errors": 0, "p50_ms": 12.3, "p95_ms": 40.1, "p99_ms": 80.2, "max_ms": 120.5},
    "state": {"count": 400, "errors": 0, "p50_ms": 10.0, "p95_ms": 30.0, "p99_ms": 60.0, "max_ms": 90.0}
  },
  "error_samples": [],
  "error_count": 0
}
```

What to check:
- `error_count` should be 0 (or explainable, e.g. 401 if credentials are wrong).
- `p95_ms` for reads should be within the target for your environment.
- `max_ms` spikes: investigate DB locks, slow queries, or tunnel/network latency.
- If testing through Cloudflare tunnel, expect higher latency than localhost.

## Interpreting common failures

| Symptom | Likely cause | Action |
| --- | --- | --- |
| Many 401s | Wrong credentials / expired tokens | Check credentials JSON, rerun login |
| Many 403 `AUTH_FORBIDDEN` | Origin/CSRF or role issue | Check `FRONTEND_ORIGIN`/CORS config; load test calls API directly (no browser origin required for login JSON, but use correct headers) |
| Many 404 on workspace/content | Event not live, level not active, pointer/gate not set | Run `scripts/seed_dev_work_data.py` or `scripts/checkout_level_workspace.py --level N` |
| 409 on workspace | Level not open / gate not satisfied | Use checkout script for the target level or advance event state properly |
| 5xx errors | Backend/DB error | Check `docker compose logs api --tail=200` and DB health |
| Timeouts | Overloaded host / DB / tunnel | Reduce users, check CPU/RAM, test localhost first |

## Safe operating procedure

1. Run read-only test first (`--users 30 --seconds 30`).
2. Increase to 40 users for 60 seconds.
3. If stable, run mixed test only on dev/staging.
4. Record results (paste JSON summary into an ops note or `docs/LOAD_TEST_REPORT.md` when keeping a run).
5. Before a real event, run on the same deployment shape (same Docker host, same tunnel/Pages path) and use real participant-count assumptions.

## Notes

- The script reuses the same account pool to simulate 30-40 sessions (multiple sessions can share test accounts in dev). For stricter realism, create 40 distinct participant accounts.
- Cloudflare tunnel adds network latency; localhost numbers are the backend baseline.
- The submission burst uses Level 1 flag endpoint and is intentionally small. Do not use it to spam a real event.
