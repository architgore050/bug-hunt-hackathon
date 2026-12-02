# REM-002 / AUD-038 — Target Architecture (authoritative when waves land)

Status: Wave 1 in flight; this document describes the TARGET state and is updated per wave. Current-state facts live in WAVE0_RECON.md until superseded.

## Process model (target)

| Process | Entry | App-schema DB identity | GT-schema DB identity | Mounts |
|---|---|---|---|---|
| Participant API | `app.participant_app:app` | `app_api` | NONE (env forbids GT names) | public, auth, state, challenges, levels, submissions, leaderboard, announcements, workspace(participant), execution(participant), malpractice_events; `/health`, `/readyz`, `/` |
| Staff/admin API | `app.staff_app:app` | `admin_api` (W3) | `gt_author` (W3) | auth, leaderboard, review, admin, admin_levels, admin_malpractice(7 admin routes), workspace_admin, execution_admin (incl. `/v1/testing/*`, `POST /v1/execution/jobs/{id}/cancel`), `/v1/ops/flags`, `/health?detail=full`, own `/readyz` |
| Evaluator worker | `evaluator_worker.py` (real entry, W3) | `evaluator_app` (W3) | `gt_reader` SELECT-only (W3) | job loop only (no HTTP) |
| Seed/migrate | `seed.py` (operator step) | pgadmin / explicit URLs | `gt_author` for GT writes | dev/CI only; never in runtime containers |

## Route routing (gateway contract)

- Public origin: participant API for participant route families; staff families (`/v1/admin*`, `/v1/review*`, `/v1/ops*`, `/v1/testing*`, `POST /v1/execution/jobs/*/cancel`, `/health?detail=full`) are REJECTED at the public origin from cutover step 4 (never routed).
- Admin origin (Cloudflare Access; owner decision D-001 Q1): staff API.
- Participant app 404s all staff paths by construction. Participant app has NO network route/credential to the staff service (compose: separate service, no published port, not on participant's upstream path; systemd: loopback + Access tunnel, residual same-VM risk tracked in DECISIONS D-003).

## Startup fail-closed (participant app, all environments)

Forbidden env names (exact + `*GT*` pattern): `DATABASE_URL_GT`, `DATABASE_URL_ADMIN`, `EVALUATOR_SPLIT`, `GT_ADMIN_PASSWORD`, `GT_READER_PASSWORD`, `GT_AUTHOR_PASSWORD`. Forbidden loaded modules: `app.db_gt`, `app.routers.admin*`, `app.evaluator*`, `app.models_gt`. Router registry scan: no staff route paths. Violation → RuntimeError (names only, never values) → nonzero exit.

## DB role matrix

See DB_ROLE_MATRIX.md (final after Wave 3; draft below).

## Mermaid — target deployment

```mermaid
flowchart LR
  subgraph public["Public origin (Cloudflare Pages)"]
    PF[participant SPA artifact]
  end
  subgraph adminorigin["Admin origin (Cloudflare Access)"]
    SF[staff SPA artifact]
  end
  PF -->|/v1 participant families| PA[participant API - app_api, NO GT env]
  SF -->|/v1 staff families| SA[staff API - admin_api + gt_author]
  SA -->|GT writes| PGT[(gt schema)]
  PA -->|app DML| PAPP[(app schema)]
  SA -->|app DML| PAPP
  EW[evaluator_worker - evaluator_app + gt_reader] -->|SELECT only| PGT
  EW -->|traced app writes| PAPP
```
