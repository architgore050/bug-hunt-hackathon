# REM-002 / AUD-038 — DB Role Matrix (draft; FINAL lands with Wave 3)

Roles created in `scripts/dev_db.sh` + `scripts/ci_bootstrap_db.sh` (bootstrap-level, never in migrations). Source of truth for grants = shipped SQL; this doc must match it exactly after Wave 3.

| Role | Used by | app schema | gt schema | audit schema | Key denials |
|---|---|---|---|---|---|
| `app_api` (existing, unchanged) | Participant API | USAGE; S/I/U/D tables; USAGE/SELECT/UPDATE sequences | none | INSERT, SELECT; seq USAGE/SELECT | any gt privilege |
| `admin_api` (NEW, W3) | Staff API | mirror of app_api DML | none directly (via separate session) | INSERT, SELECT; seq USAGE/SELECT | gt access; evaluator writer access |
| `evaluator_app` (NEW, W3) | Evaluator worker | SELECT all; INSERT/UPDATE traced write set (submissions, review_items, award_claims, score_ledger, leaderboard_snapshots, jobs, execution_*, artifact/workspace fence tables — full trace in W3) | none | INSERT, SELECT; seq grants | gt access; app over-privileges (canary probe: UPDATE app.users must fail) |
| `gt_reader` (NEW, W3) | Evaluator worker GT reads | none | USAGE; SELECT on gt_bugs, gt_aliases, gt_locations, gt_flags ONLY | none | gt writes/CREATE; gt_test_cases; gt_revisions |
| `gt_author` (NEW, W3) | Staff GT authoring + seed GT writes | none | USAGE; SELECT/INSERT/UPDATE on gt_bugs, gt_locations, gt_aliases, gt_flags, gt_revisions | INSERT + seq USAGE (GT handlers audit_write on GT session) | DELETE/TRUNCATE/CREATE; gt_test_cases; app access |
| `gt_admin` (legacy) | nobody after W3 cutover | (current: CREATE + ALL — over-privileged) | full DML + CREATE | INSERT, SELECT | FROZEN; revoked W5 after owner sign-off |
| `scheduler` (legacy, dormant) | nobody | ALL on app | none | — | FROZEN; revoked W5 |

Default privileges + sequence grants mirrored for every new role (asserted by test_db_role_grants.py, W3).
