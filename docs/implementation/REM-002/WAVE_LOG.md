# REM-002 / AUD-038 — Wave Log

## Wave 0 — Baseline, threat map, plan — 2026-12-03 — DONE

- Agents: W0-a recon (WAVE0_RECON.md), W0-b planner (WAVE_PLAN.md), W0-c plan-reviewer (PLAN_REVIEW.md).
- Base SHA `80c7dddd`. All 10 spec §3 facts CONFIRMED (2 staler than spec: GT engine already lazy; API does not import evaluator modules).
- Plan review verdict: APPROVED WITH REQUIRED CHANGES; 3 blockers + 8 majors; all amendments applied as WAVE_PLAN.md §8 (binding).
- Key discoveries: `evaluator_worker.py` is dead wiring; `gt_admin` over-privileged (ALL on app schema); participant-reachable subprocess `/v1/levels/{n}/tests/run` inherits full API env; systemd units share one env file; CI trigger healthy ("ain]" was a rendering artifact).
- Baseline tests (sandbox, no-DB subset): 132 passed in 4.95s.
- Docs produced: SPEC.md (governing contract), WAVE0_RECON.md, WAVE_PLAN.md, PLAN_REVIEW.md, STATUS.md, DECISIONS.md, DB_ROLE_MATRIX.md, ARCHITECTURE.md, OPERATIONS.md, this log.
- No PR yet (docs-only wave; implementation PR opens with Wave 1).

## Wave 1 — Participant app structurally GT-free — IN PROGRESS

- Agents: A (app core: db/db_gt/config*/http_stack/factories/shim/tests), B (router splits: workspace/execution/malpractice/level_domain/runner-scrub), lead (conftest + integration + reviews + PR).
- Review cycles: pending.

## Wave 1 — implementation record — 2026-12-03

**Changed (45 files, +4302/-1632):**
- NEW: app/{db_gt,config_staff,config_evaluator,http_stack,participant_app,staff_app,level_domain}.py, routers/{workspace_admin,execution_admin,malpractice_events}.py, tests/test_process_isolation.py (23 tests)
- SPLIT: db.py (GT-free; engine init-injected via db_gt.py), config.py (participant-safe Settings; validate_participant_startup fail-closed), workspace.py (12 participant routes stay; 10 organizer move), execution.py (7 stay; 12 move), admin_malpractice.py (7 admin stay; ingest moves), levels.py (level_domain extraction + _build_runner_env allowlist scrub for hidden-test runner), main.py → transitional combined shim (Wave 4 deletes)
- MECHANICAL: admin.py/evaluator.py/evaluator_level.py/seed.py/worker.py (gt_session from db_gt; seed URL params; worker init_gt_engine), auto_submit.py (imports level_domain, kills worker→router dep)
- TESTS: conftest.py (GT env vars popped; participant_client/staff_client/composite gateway client dispatching by staff app's real route table; in-process GT init fixture), 6 test files (db_gt imports), test_config/test_gt_isolation updated
- DEPLOY/CI: run_dev.sh (3 processes: participant :8100 env-scrubbed, staff :8101, worker), e2e_journey.py (--staff-base + 404 assertions on participant base), ci.yml (process-isolation job, no DB needed; shard guard satisfied)
**Local evidence (post-review):** test_process_isolation.py 31 passed; test_config 30 passed; no-DB subset 106-136 passed; pytest --collect-only 894 collected; compileall clean; route sets: union(participant, staff) == combined shim (158 routes); 0 privileged paths + 0 non-standard route objects on participant app; 0 GT symbols in db.py/Settings.
**PR:** https://github.com/devansh1012007/bug-hunt-hackathon/pull/71 (commits a59f59e, 0f36b9a, + round-2 fixes)

## Wave 1 — review cycle record

**Round 1 (fresh contexts, parallel):** Reviewer 1 (W1-R1-a, security) NOT SATISFIED: MAJOR-1 EVALUATOR_SPLIT production deadlock (both reviewers independently), MAJOR-2 Mount-blind route scan, +5 minors. Reviewer 2 (W1-R1-b, implementation) NOT SATISFIED: MAJOR-2 composite client lifespan always raises, MAJOR-3 GT-DSN sentinel dropped, +7 minors/notes. Verbatim moves/shim equivalence/conftest dispatch verified sound by both.
**Round 1 fixes (commit 0f36b9a):** EVALUATOR_SPLIT acknowledgment moved to validate_combined_app_production_config (shim-only); participant/staff factories boot in production; Mount recursion + any-mount violation in route scan; composite lifespan staff-only; validate_gt_dsn_for_production wired into staff lifespans; env token-boundary matcher; app.evaluator* prefix patterns; vite staff proxy; run_dev e2e hint; honest docstrings + GROUND_TRUTH_ISOLATION/SECURITY_ARCHITECTURE surgical fixes. 6 new regression tests.
**Round 2 (fresh contexts, parallel):** Reviewer 1 (W1-R2-a) NOT SATISFIED: MAJOR-1 shim lost dev-GT-DSN sentinel (regression vs base), MAJOR-2 mount-inside-include_router blind spot, MAJOR-3 evaluator worker no DSN validation, +3 minors/notes. Reviewer 2 (W1-R2-b) SATISFIED: 4 minors (worker DSN — same as R2-a M3; stale wave log; dead staff lifespan; CI split stack deferred).
**Round 2 fixes (this commit):** GT-DSN validation consolidated INSIDE init_staff_gt_engine (single wiring point: staff app + shim both covered, duplicated lifespan blocks removed, dead module-level lifespan deleted); worker.main validates DSN before init (process_name=bughunt-evaluator); iter_nonstandard_route_objects strict type-allowlist walk (catches Mount anywhere incl. inside included routers, Host, bare Router) replacing iter_app_mounts; vite regex proxy for /v1/execution/jobs/*/cancel; env scrub helper unified on config.is_forbidden_participant_env (public predicate); OPERATIONS.md health naming. 4 new/updated regression tests (mount-inside-include, bare Router, shim DSN refusal, worker DSN refusal).
**Accepted deferrals (recorded):** CI e2e runs the shim only until Wave 4 deployment wiring (3-process CI stack is Wave 4 scope); README/DEPLOYMENT_RUNBOOK entrypoint text updates Wave 4; worker-side podman/git child env + runner stdin/cwd Wave 3; startup checks are a snapshot — AST import allowlist is the backstop for post-startup lazy imports.
**Cycle status:** COMPLETE — 3 review iterations (contract minimum 2). Round 3 (W1-R3-a, fresh context) verified all 3 round-2 majors CLOSED via 16 subprocess probes; no new issues; both reviewers SATISFIED. Two nano-notes deferred: compose comment names validate_production_config (guarantee holds, name imprecise — fix in W4); iter_route_signatures mount-prefix composition inert (mounts blanket-flagged by type).
**Wave 1 CLOSED at commit 0682ceb.**

## Wave 2 — GT authoring separation — 2026-12-03 — commit 71bbf93

- admin_gt.py (4 GT endpoints + models) + gt_authoring.py (editable-challenge lock, two-session boundary doc) extracted VERBATIM (AST: 11 moved defs identical, 67 remaining unchanged, 0 lost); admin.py GT-free; staff-only mounts; allowlist updated; new importer-isolation test.
- Review: both reviewers SATISFIED round 1 (W23-R1-a/b) — no blockers; minor stale docstring fixed in round-2 commit.
- Evidence: 62 isolation+config passed; 895 collected; staff route set identical; union(participant,staff)==shim(158).

## Wave 3 — DB roles + evaluator split — 2026-12-03 — commits bb7c1cb, 959bae0, 879a4xx

- New roles admin_api/evaluator_app/gt_reader/gt_author (both bootstrap scripts; frozen legacy roles); real evaluator_worker.py (own settings, DSN validation, identity pinning evaluator_app+gt_reader, user=-override rejection, db.init_app_engine rebinding); worker.run_loop extraction (semantics preserved); conftest GT engine → gt_author identity; test_db_role_grants.py (CI/PG) + test_gt_isolation probes.
- Review R1 (dual): W3 NOT SATISFIED — blockers: missing schema-app USAGE; missing submission_artifacts INSERT; test_scoring app-read via gt_session. Majors: identity not pinned; sentinels missing. Fixed in 959bae0.
- Review R2 (dual): W3 NOT SATISFIED — blockers: execution_sessions needs UPDATE (destroy_sessions_for_workspace in leader cycle — the R1 fix over-corrected); default-privilege test expectations stale (gt_author gt defaults removed). Majors: pinning bypass via ?user=; matrix drift; ruff format; no pinning tests. Fixed in this commit (+ scheduler_dev sentinel, ruff clean across backend).
- R3 verification (dual, fresh): BOTH SATISFIED — all round-2 blockers CLOSED (execution_sessions UPDATE re-traced; default-priv test exact vs SQL; pinning unbypassable + tested; sentinels complete; matrix exact 12/12/6/1; ruff clean 133 files; CI guard simulation passes all 67 files; e2e legacy DSNs untouched). Carried to W4/W5: compose db-init new-role password sync; behavioral evaluator_app execution journey; validate_app_dsn_for_production production-branch test; matrix count nit; WAVE_LOG hash nit (this entry).
**Waves 2+3 CLOSED at 1806eee.**
