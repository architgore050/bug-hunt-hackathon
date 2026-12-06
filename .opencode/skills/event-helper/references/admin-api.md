# Organizer admin API map

All paths are relative to the **staff base**, which already includes `/v1`:

- Event stack: `http://127.0.0.1:15174/v1` (staff SPA nginx proxies `/v1` to the staff API)
- Dev stack: `http://127.0.0.1:8101/v1`

This map is verified against `backend/app/routers/*` in this repo. If a route 404s, hand an `explore` subagent the router name and ask it to grep the exact path; do not guess repeatedly.

## Auth and elevation

| Method | Path | Notes |
|---|---|---|
| POST | `/auth/login` | `{"email","password"}`. Access token is short-lived (about 10 min). |
| POST | `/auth/refresh` | Uses the refresh cookie; same-origin only. |
| POST | `/auth/step-up` | `{"password"}`. Required by lifecycle, release, config, GT, penalty and other dangerous writes. Valid about 5 min. |

Send `Authorization: Bearer <access_token>`. Every admin write takes a `reason` field; it lands in the permanent audit trail.

## Event lifecycle and configuration

| Method | Path | Notes |
|---|---|---|
| GET | `/admin/events` | List events. |
| POST | `/admin/events` | Create an event (draft). |
| POST | `/admin/events/{event_id}/status` | `{"status":"ready|live|closed|finalized","reason"}`. The `live` transition is gated by readiness. |
| GET | `/admin/events/{event_id}/readiness` | Checklist items. |
| POST | `/admin/events/{event_id}/readiness/{key}` | `{"state":"checked|unchecked","reason"}`. |
| POST | `/admin/events/{event_id}/config` | Event config JSON (supports freeze). |
| GET | `/admin/events/{event_id}/live` | Control-room view: stages, job queue, review backlog. |
| GET | `/admin/events/{event_id}/progress` | Team progress matrix. |
| GET | `/admin/events/{event_id}/ledger` | Append-only score ledger. |
| GET | `/admin/events/{event_id}/config/revisions` | Event config revision history. |
| GET | `/admin/events/{event_id}/export/{kind}` | CSV export by kind (for example `results`). |
| GET | `/admin/system/health` | Jobs, outbox, pools, feature flags. |
| POST | `/admin/jobs/auto-submit` | Run the auto-submit scan. |
| POST | `/admin/jobs/{job_id}/requeue` | Requeue a stuck job. |

## Stages and levels

| Method | Path | Notes |
|---|---|---|
| POST | `/admin/events/{event_id}/stages` | Create a stage. |
| POST | `/admin/stages/{stage_id}/control` | `{"action":"seal|arm|start|pause|resume|end|extend","reason",...}`. Extend takes the new deadline. |
| POST | `/admin/stages/{stage_id}/release` | `{"action":"evaluate|release","reason"}`. Release needs publication markers. |
| POST | `/admin/events/{event_id}/levels/bootstrap` | Creates the four level stages (empty config shells; content still needs authoring). |

## Teams, participants, repository

| Method | Path | Notes |
|---|---|---|
| POST | `/admin/events/{event_id}/teams` | Create a team (join code). |
| POST | `/admin/events/{event_id}/participants` | Create a passwordless participant and attach to a team. Does not set `is_lead`. |
| PATCH | `/admin/events/{event_id}/participants/{user_id}/team` | Move a participant to another team. |
| DELETE | `/admin/events/{event_id}/participants/{user_id}` | Remove a participant. |
| GET | `/admin/events/{event_id}/assignment` | Team-to-challenge assignment. |
| POST | `/admin/events/{event_id}/time-adjustment` | Per-participant time adjustment. |
| POST | `/admin/events/{event_id}/repo-options` | Create or override the repo option mapping. |
| POST | `/admin/teams/{team_id}/repo-lock` | Admin override of a team's repository lock. |
| POST | `/admin/users/{user_id}/password-reset` | Staff password reset (sessions revoked). Step-up. |

## Registration import (Google Forms Excel export)

| Method | Path | Notes |
|---|---|---|
| POST | `/admin/events/{event_id}/registration-import/preview` | Dry-run parse of the `.xlsx`; no writes. |
| POST | `/admin/events/{event_id}/registration-import/commit` | Atomically creates teams, participant accounts and memberships; idempotent and re-checks the file sha256. |

Driver: `scripts/import_registrations.py convert|preview|commit` (see `references/event-tooling.md`). Always preview before commit, and never paste participant data into a report.

## Challenges, ground truth, flags

| Method | Path | Notes |
|---|---|---|
| POST | `/admin/events/{event_id}/challenges` | Create a challenge version. |
| POST | `/admin/challenges/{challenge_id}/files` | Upload one participant file per call. |
| POST | `/admin/challenges/{challenge_id}/freeze` | Freeze the file set. |
| POST | `/admin/challenges/{challenge_id}/publish` | Publish. |
| POST | `/admin/challenges/{challenge_id}/ground-truth/bugs` | Add GT bug. |
| GET/POST | `/admin/challenges/{challenge_id}/ground-truth/flags` | List / add GT flag. |
| PATCH | `/admin/challenges/{challenge_id}/ground-truth/flags/{flag_id}` | Edit a flag. |

Never write SQL against `gt.*`; use these routes.

## Side quests

| Method | Path | Notes |
|---|---|---|
| GET/POST | `/admin/events/{event_id}/sidequest/revisions` | List / create a draft revision. |
| GET/PUT | `/admin/events/{event_id}/sidequest/revisions/{version_no}` | Read / edit a draft. |
| GET | `/admin/events/{event_id}/sidequest/revisions/{version_no}/preview` | Preview by audience. |
| POST | `/admin/events/{event_id}/sidequest/revisions/{version_no}/publish` | Publish into the Level 3 stage config. Blocked once Level 3 starts. |
| POST | `/admin/events/{event_id}/sidequest/import` | Import a package. |

## Review, disputes, scoring

| Method | Path | Notes |
|---|---|---|
| GET | `/review/queue` | Reviewer queue (reviewer role). |
| POST | `/review/items/{item_id}/claim` | Claim an item. |
| POST | `/review/items/{item_id}/decision` | Decision + rubric. |
| POST | `/review/items/{item_id}/release` | Release a reviewed item's feedback. |
| GET | `/admin/disputes` | Open disputes. |
| POST | `/admin/disputes/{dispute_id}/resolve` | Resolve with an outcome. |
| POST | `/admin/adjustments` | Manual ledger adjustment (reversal-style). Step-up. |
| POST | `/admin/submissions/{submission_id}/rescore` | Rescore a terminal submission. Step-up. |
| POST | `/admin/execution/submissions/{submission_id}/official-run-signature` | Official-run signature. Step-up. |

## Malpractice, incidents and integrity

| Method | Path | Notes |
|---|---|---|
| GET | `/admin/malpractice/event-types` | Allowed incident event types. |
| GET | `/admin/events/{event_id}/incidents` | Event incidents. |
| GET | `/admin/incidents/{incident_id}` | Incident detail. |
| PATCH | `/admin/incidents/{incident_id}/status` | Incident status transition. |
| POST | `/admin/incidents/{incident_id}/notes` | Add an operator note. |
| POST | `/admin/incidents/{incident_id}/warning` | Issue a warning. |
| POST | `/admin/incidents/{incident_id}/penalty` | Apply a penalty. Step-up. |
| GET/POST | `/admin/copy-paste-penalty` | Read / apply the copy-paste penalty policy. |
| POST | `/admin/integrity/scan` | Run the integrity scan. |

## Sessions and workspaces

| Method | Path | Notes |
|---|---|---|
| POST | `/admin/sessions/{session_id}/revoke` | Revoke a live session. |
| GET | `/admin/workspaces` | List workspaces. |
| POST | `/admin/workspaces/{workspace_id}/revoke` | Revoke a workspace. |
| POST | `/admin/workspaces/{workspace_id}/compact` | Post-event compaction (flag-gated). |

## Notifications and flags

| Method | Path | Notes |
|---|---|---|
| POST | `/admin/events/{event_id}/announcements` | `{"title","body","audience":"all|participants|staff"}`. |
| GET | `/admin/ops/flags` | Effective runtime flags. |
| POST | `/admin/ops/flags/{name}` | `{"enabled","reason"}`. A flag can only be disabled unless the env ceiling allows it. |

## Execution plane

| Method | Path | Notes |
|---|---|---|
| GET | `/admin/execution/health` | Execution health. |
| GET/POST | `/admin/execution/toolchains(...)` | List / upsert a toolchain profile. |
| POST | `/admin/execution/toolchains/{id}/status` | ready / draft / quarantined. |
| GET/POST | `/admin/execution/challenges/{cv_id}/commands` | List / register an approved command. |
| POST | `/admin/execution/fallback/heartbeat` | Keep fallback capacity healthy. |
| POST | `/execution/jobs/{job_id}/cancel` | Organizer cancel. |
| POST | `/admin/execution/jobs/{job_id}/requeue` | Requeue a stalled job. |

## Audit

| Method | Path | Notes |
|---|---|---|
| GET | `/admin/audit` | Audit entries. |
| GET | `/admin/audit/verify` | Verify the hash chain. Run after every admin burst. |

## Minimal flow

```bash
BASE=http://127.0.0.1:15174/v1
TOKEN=$(curl -fsS -X POST "$BASE/auth/login" -H 'Content-Type: application/json' \
  -d "{\"email\":\"$EVENT_EMAIL\",\"password\":\"$EVENT_PASSWORD\"}" | jq -r .access_token)
curl -fsS -X POST "$BASE/auth/step-up" -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d "{\"password\":\"$EVENT_PASSWORD\"}"
curl -fsS "$BASE/admin/events" -H "Authorization: Bearer $TOKEN" | jq '.events[].id'
```

Never echo `$TOKEN` or `$EVENT_PASSWORD` in a report or log.
