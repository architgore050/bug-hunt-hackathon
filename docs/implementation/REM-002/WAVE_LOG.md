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
**Local evidence:** test_process_isolation.py 23 passed; no-DB subset 136 passed (incl. regenerated-flag consistency); pytest --collect-only 886 collected (no import errors); compileall clean; route sets: union(participant, staff) == combined shim; 0 privileged paths on participant app; 0 GT symbols in db.py/Settings.
**Review cycles:** ROUND 1 PENDING (2 independent fresh-context reviewers).
