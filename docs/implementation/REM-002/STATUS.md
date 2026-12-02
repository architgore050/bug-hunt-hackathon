# REM-002 / AUD-038 — Implementation STATUS

**Last updated:** 2026-12-03 (Wave 1 in flight)

| Item | Value |
|---|---|
| Base SHA (main at program start) | `80c7ddddf037509356b400c6feae8fc5709150fb` |
| Implementation branch | `fix/rem-002-process-isolation` (from latest `main`) |
| Implementation PR | to be created at end of Wave 1 (targets `main`) |
| Related but SEPARATE PRs | #67 (scoring/admin workstream — DO NOT TOUCH), #68 (docs assignment for REM-002), #69 (DB-4 docs) |
| Current wave | Wave 3 round-2 fixes landed; verification round pending, then Wave 4 (deployment + frontend) |
| Next action | Agent B: admin.py GT extraction to admin_gt.py. Agent C: roles + real evaluator_worker. Lead: integrate, dual review each wave |
| Blockers | None (owner packet questions recorded in DECISIONS.md — proceeding on safe defaults, gates closed where decisions pend) |

## Wave state

| Wave | State | Notes |
|---|---|---|
| 0 — Baseline/threat map/plan | DONE | WAVE0_RECON.md, WAVE_PLAN.md (+ §8 amendments), PLAN_REVIEW.md (APPROVED WITH REQUIRED CHANGES, all amendments applied) |
| 1 — Participant app GT-free | DONE (commit 0682ceb; PR #71; 3 review iterations, both reviewers satisfied) | Agent A: db/db_gt/config*/http_stack/participant_app/staff_app/main-shim + tests. Agent B: workspace/execution/malpractice router splits + level_domain + runner env scrub. Lead: conftest, integration, review cycles, PR |
| 2 — Staff/GT authoring separation | DONE (commit 71bbf93; both reviewers SATISFIED round 1; verbatim AST-verified) |
| 3 — Evaluator + DB roles | DONE (commits bb7c1cb, 959bae0, +round-2 fixes; review cycles: R1 dual (blockers found), R2 dual (blockers found), R3 verification pending) |
| 4 — Frontend split + deployment | PENDING | Agent D (compose/systemd/scripts/gateway) + Agent E (two vite builds, artifact scan, CI) |
| 5 — Adversarial verification + docs | PENDING | verify_split.py, readiness item derived, legacy revoke, docs rewrite |

## Review contract state (spec §5)

Every wave requires ≥2 full review/fix iterations, each iteration = 2 independent fresh-context code-review agents. Current cycle: Wave 1 reviews not yet started (wave implementation in flight).

## Environment notes for any restarted agent

- Repo: `/home/z/my-project/work/bug-hunt-hackathon` (git clone; `gh` CLI at `/home/z/my-project/bin/gh`, authenticated as devansh1012007; `gh auth setup-git` done for pushes).
- No PostgreSQL in sandbox: run no-DB tests via `cd backend && PGPORT=5499 python3 -m pytest tests/test_matching.py tests/test_config.py tests/test_argon2_bound.py tests/test_virtual_paths.py tests/test_flag_hygiene.py tests/test_storage_adapter.py tests/test_rate_limit_eviction.py tests/test_evaluator_matching.py tests/test_auth_security_primitives.py -q` (baseline: 132 passed). Deps installed system-wide from `backend/requirements.txt`. Full suite runs in CI (PG 17 service containers, 8 shards).
- CI trigger on `main` is healthy (`branches: [main]`; earlier "ain]" reading was a terminal rendering artifact).
- Parallel agents share ONE worktree: file ownership must stay disjoint (see WAVE_PLAN.md §3 ownership matrix + §8 amendments).
