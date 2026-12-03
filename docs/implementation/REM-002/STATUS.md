# REM-002 / AUD-038 — Implementation STATUS

**Last updated:** 2026-12-05 (Wave 4 in flight)

| Item | Value |
|---|---|
| Base SHA (main at program start) | `80c7ddddf037509356b400c6feae8fc5709150fb` |
| Implementation branch | `fix/rem-002-process-isolation` (from latest `main`) |
| Implementation PR | to be created at end of Wave 1 (targets `main`) |
| Related but SEPARATE PRs | #67 (scoring/admin workstream — DO NOT TOUCH), #68 (docs assignment for REM-002), #69 (DB-4 docs) |
| Current wave | Wave 4 (deployment split + frontend artifacts): Agent D (deployment wiring) LANDED in worktree — 3-service compose/systemd/Dockerfile/run_dev, main.py deleted, route-inventory tests, e2e split assertions, check_no_evaluator_split.sh guard, runbook/OPERATIONS/ARCHITECTURE final. Agent E (frontend split + CI) in flight |
| Next action | Lead: integrate D+E; assign the 3 mechanical test-file import fixes (test_error_http/test_body_size_limits/test_uuid_boundaries still import the deleted app.main); Agent E: ci.yml e2e job must boot the 3-process stack (`--staff-base`) and wire the guard script |
| Blockers | None new (D-003 network segmentation + D-001 admin hostname still owner decisions; Wave 5 closes verification/evidence/revocation) |

## Wave state

| Wave | State | Notes |
|---|---|---|
| 0 — Baseline/threat map/plan | DONE | WAVE0_RECON.md, WAVE_PLAN.md (+ §8 amendments), PLAN_REVIEW.md (APPROVED WITH REQUIRED CHANGES, all amendments applied) |
| 1 — Participant app GT-free | DONE (commit 0682ceb; PR #71; 3 review iterations, both reviewers satisfied) | Agent A: db/db_gt/config*/http_stack/participant_app/staff_app/main-shim + tests. Agent B: workspace/execution/malpractice router splits + level_domain + runner env scrub. Lead: conftest, integration, review cycles, PR |
| 2 — Staff/GT authoring separation | DONE (commit 71bbf93; both reviewers SATISFIED round 1; verbatim AST-verified) |
| 3 — Evaluator + DB roles | DONE (commits bb7c1cb, 959bae0, +round-2 fixes; review cycles: R1 dual (blockers found), R2 dual (blockers found), R3 verification pending) |
| 4 — Frontend split + deployment | Agent D (deployment) DONE in worktree, review pending; Agent E (frontend/CI) in flight | D: compose/systemd/Dockerfile/run_dev/e2e/guard-script/docs + main.py deletion + route-inventory tests (see WAVE_LOG Wave 4). E: two vite builds, artifact scan, CI e2e 3-process stack |
| 5 — Adversarial verification + docs | PENDING | verify_split.py, readiness item derived, legacy revoke, docs rewrite, dead-code removal (validate_combined_app_production_config + test_config sentinel block, worker.py retirement decision) |

## Review contract state (spec §5)

Every wave requires ≥2 full review/fix iterations, each iteration = 2 independent fresh-context code-review agents. Current cycle: Wave 4 implementation landing (D done, E in flight); Wave 4 dual review starts once D+E are integrated.

## Environment notes for any restarted agent

- Repo: `/home/z/my-project/work/bug-hunt-hackathon` (git clone; `gh` CLI at `/home/z/my-project/bin/gh`, authenticated as devansh1012007; `gh auth setup-git` done for pushes).
- No PostgreSQL in sandbox: run no-DB tests via `cd backend && PGPORT=5499 python3 -m pytest tests/test_matching.py tests/test_config.py tests/test_argon2_bound.py tests/test_virtual_paths.py tests/test_flag_hygiene.py tests/test_storage_adapter.py tests/test_rate_limit_eviction.py tests/test_evaluator_matching.py tests/test_auth_security_primitives.py -q` (baseline: 132 passed). Deps installed system-wide from `backend/requirements.txt`. Full suite runs in CI (PG 17 service containers, 8 shards).
- CI trigger on `main` is healthy (`branches: [main]`; earlier "ain]" reading was a terminal rendering artifact).
- Parallel agents share ONE worktree: file ownership must stay disjoint (see WAVE_PLAN.md §3 ownership matrix + §8 amendments).
