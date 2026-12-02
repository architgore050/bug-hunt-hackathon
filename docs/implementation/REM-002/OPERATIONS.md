# REM-002 / AUD-038 — Operations (env files, deployment, rollback)

Status: Wave 1 in flight. Sections marked (W4) land with Wave 4. NEVER record secret values here.

## Environment files by service (target, W4)

| Service | Env source | Variables (names only) |
|---|---|---|
| participant API (systemd `bughunt-api.service`) | `/etc/bughunt/bughunt.env` (reduced) | DATABASE_URL_APP (app_api), JWT_SECRET, ENVIRONMENT, PROFILE, FRONTEND_ORIGIN — NO GT vars (startup fails closed) |
| staff API (systemd `bughunt-staff-api.service`, NEW) | `/etc/bughunt/bughunt-staff.env` | DATABASE_URL_APP (admin_api), DATABASE_URL_GT (gt_author), JWT_SECRET, ENVIRONMENT, PROFILE, FRONTEND_ORIGIN (admin origin) |
| evaluator (systemd `bughunt-worker.service`) | `/etc/bughunt/bughunt-worker.env` (own file, no longer shared) | DATABASE_URL_APP (evaluator_app), DATABASE_URL_GT (gt_reader), ENVIRONMENT |
| compose | per-service env blocks | same split; staff-api has no published port; api has no DATABASE_URL_GT/EVALUATOR_SPLIT |

## Cutover order (WAVE_PLAN §5 + §8 amendments)

1. Additive: create new roles via bootstrap re-run (pgadmin). 2. Worker → evaluator_app/gt_reader. 3. Start staff API (admin_api/gt_author). 4. Gateway: public origin rejects staff families; admin origin routes staff API; publish split artifacts. 5. Redeploy participant API with reduced env (fail-closed active). 6. verify_split.py evidence. 7. Rotate + revoke gt_admin/scheduler (owner sign-off).

## Rollback rules (GLOBAL INVARIANT)

- NO rollback step may restore a GT credential or env var to the participant process.
- Rollback = revert gateway routes to previous ISOLATED upstreams, or code-rollback to the previous isolated revision; never to the combined process with GT env.

## Health checks

- Participant `/health` public probe reports capability assertions only (no values) — e.g. today's `database_gt: "owned-by-evaluator"` marker becomes `"not-held-by-this-process"` in Wave 2; `/readyz` exercises the DB probe. Staff `/readyz` additionally exercises GT engine health (W2+).

## Secret rotation

- Role passwords rotated via bootstrap script params (compose) or ALTER ROLE (systemd); documented fully in DEPLOYMENT_RUNBOOK.md at W4/W5. gt_admin/scheduler rotation+drop procedure at W5.
