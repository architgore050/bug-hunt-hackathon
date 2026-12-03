# REM-002 / AUD-038 — Target Architecture (authoritative when waves land)

Status: FINAL (Wave 4, 2026-12-05). The target state below is ACHIEVED in code and manifests: the transitional combined app (`app/main.py`) is deleted, every deployment entrypoint (compose, Dockerfile, systemd, run_dev.sh) runs the split processes, and the retired acknowledgment variable is guarded out of runtime manifests by `scripts/check_no_evaluator_split.sh`. Historical baseline facts remain in WAVE0_RECON.md.

## Process model (FINAL — matches docker-compose.yml, deploy/systemd/*, scripts/run_dev.sh)

| Process | Entry | App-schema DB identity | GT-schema DB identity | Mounts |
|---|---|---|---|---|
| Participant API | `app.participant_app:app` (:8100, public origin) | `app_api` | NONE (env forbids GT names; startup fails closed) | public, auth, state, challenges, levels, submissions, leaderboard, announcements, workspace(participant), execution(participant), malpractice_events; `/health` (public probe), `/readyz`, `/` — 78 route signatures (development mode), pinned by the committed inventory in `backend/tests/test_process_isolation.py` |
| Staff/admin API | `app.staff_app:app` (:8101, admin origin only; no published compose port / loopback bind under systemd) | `admin_api` | `gt_author` | auth, leaderboard, review, admin, admin_levels, admin_malpractice(7 admin routes), admin_gt (GT authoring), workspace_admin, execution_admin (incl. `/v1/testing/*`, `POST /v1/execution/jobs/{id}/cancel`), `/v1/ops/flags`, `/health?detail=full`, own `/readyz` — 103 route signatures (development mode; 102 pre-merge, +1 from PR #67's `POST /v1/review/items/{item_id}/release`), pinned by the committed inventory |
| Evaluator worker | `evaluator_worker.py` (identity-pinned; the legacy `worker.py` entrypoint is wired into NO manifest) | `evaluator_app` | `gt_reader` SELECT-only | job loop only (no HTTP) |
| Seed/migrate | `seed.py` (operator step) | pgadmin / explicit URLs | `gt_author` for GT writes | dev/CI only; never in runtime containers |

## Route routing (gateway contract — full map in DEPLOYMENT_RUNBOOK §6.6)

- Public origin: participant API for participant route families; staff families (`/v1/admin*`, `/v1/review*`, `/v1/ops*`, `/v1/testing*`, `POST /v1/execution/jobs/*/cancel`, `/health?detail=full`) are REJECTED at the public origin from cutover step 4 (never routed).
- Admin origin (Cloudflare Access; owner decision D-001): staff API.
- Participant app 404s all staff paths by construction (proven by `test_staff_paths_404_on_participant_app` and the e2e split-stack probes). Participant app has NO network route/credential to the staff service (compose: staff-api has no published port and the participant app has no ADDRESS configured to call it — same-network reachability is the recorded residual risk, DECISIONS D-003; systemd: loopback + Access tunnel, residual same-VM risk also D-003).

## Startup fail-closed (participant app, all environments)

Forbidden env names (exact + `*GT*` token + `GROUND_TRUTH*` pattern): `DATABASE_URL_GT`, `DATABASE_URL_ADMIN`, the retired acknowledgment variable, `GT_ADMIN_PASSWORD`, `GT_READER_PASSWORD`, `GT_AUTHOR_PASSWORD`. The scan covers BOTH the process environment and the dotenv file pydantic-settings reads (`.env` in the process cwd), so a stale dev `.env` cannot smuggle a GT credential (PR final review R1 MINOR-2). Forbidden loaded modules: `app.db_gt`, `app.routers.admin*`, `app.evaluator*`, `app.models_gt`. Router registry scan: no staff route paths, no non-standard route objects (Mount/Host/bare Router). Violation → RuntimeError (names only, never values) → nonzero exit. The retired acknowledgment is DEAD: no live entrypoint reads it (`test_evaluator_split_acknowledgment_is_dead_code`), and `scripts/check_no_evaluator_split.sh` keeps it out of runtime manifests. The staff GT DSN is identity-pinned to `gt_author` in every environment (PR final review R1 NOTE-2), mirroring the evaluator worker's pinning.

## DB role matrix

See DB_ROLE_MATRIX.md (FINAL since Wave 3; grants = `scripts/dev_db.sh` + `scripts/ci_bootstrap_db.sh`, asserted by `backend/tests/test_db_role_grants.py`).

## Mermaid — FINAL deployment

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
  PA -.->|NO route/address/credential| SA
```
