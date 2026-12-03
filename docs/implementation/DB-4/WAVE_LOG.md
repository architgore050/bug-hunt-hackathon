# DB-4 WAVE_LOG

Per-wave log: commits, files, tests, both review/fix iterations (R1+R2 twice, fresh
contexts), findings + disposition, PR updates. Agent-type mapping note (recorded per
PROMPT.md §3): this environment's installed sub-agent capabilities are `general-purpose`
(used for general, code, code-review, plan-reviewer roles), `Plan` (planner) and
`Explore` (fast read-only recon). Each Task invocation is stateless = fresh context.

---

## Wave 0 — baseline, ownership, data-risk inventory (IN PROGRESS)

### Setup + baseline (orchestrator)

- gh CLI 2.63.2 installed at `/tmp/gh-install/gh` (symlink `/usr/local/bin/gh`); authed
  as `devansh1012007` (PAT via env; token never written into any repo file).
- Clone: `/home/z/my-project/bug-hunt-hackathon`; base = fork `main` @ `22dadfe4`.
- PR #67 (fork, scoring/admin workstream) MERGED at base HEAD; kept separate.
- Branch `fix/db-4-event-scoped-state-integrity` created from main; carried docs-only
  ownership commit `1473612` (from `spec/db-4-event-scoped-state` @ `aeed7a7`, PR #69).
- Archit discovery recorded in `ARCHIT_STATUS.md` (upstream PR #93 OPEN, head `281b8a6117`,
  migration `0025_event_scoped_flow_uniqueness.sql` fetched and studied read-only).
- Environment facts recorded in `STATUS.md` (no PostgreSQL server binaries in sandbox).
- Docs skeleton created: SPEC.md (copy), PROMPT.md, STATUS.md, ARCHIT_STATUS.md,
  WAVE_LOG.md (this file). SOURCE_MATRIX / AUTH_EMAIL_BRIEF / QUERY_MAP / PLAN /
  PLAN_REVIEW / DECISIONS / SCHEMA_MAP / MIGRATION_RUNBOOK to follow from the wave's
  sub-agent outputs.

### Sub-agent dispatch (Wave 0)

- [W0-G1] general-purpose — source/requirement matrix → `SOURCE_MATRIX.md`
- [W0-G2] general-purpose — auth/email decision brief → `AUTH_EMAIL_BRIEF.md`
- [W0-G4] general-purpose — participant query/call-site map → `QUERY_MAP.md`
- [W0-G3] orchestrator-run — Archit remote discovery → `ARCHIT_STATUS.md` (done above)
- [W0-P1] Plan agent — phased plan → `PLAN.md`
- [W0-PR1] general-purpose (plan-reviewer) — red-team → `PLAN_REVIEW.md`, then planner
  revision until accepted.

Review iterations for this wave (contract: R1+R2 fresh contexts, two iterations; reports
in REVIEW_W0_ITER1_R1.md, REVIEW_W0_ITER1_R2.md, REVIEW_W0_ITER2_R1.md,
REVIEW_W0_ITER2_R2.md):

- **Iteration 1, R1** (general-purpose, fresh): SATISFIED-WITH-NITS — 0 blocker /
  0 major / 4 minor; 56/56 factual spot-checks true. Minors: runbook lease preflight
  join on non-existent `l.id`; runbook §5 name placeholders vs PLAN names; SCHEMA_MAP
  `execution_leases(id)` column slip; DECISIONS "packet sent" wording pre-PR.
- **Iteration 1, R2** (general-purpose, fresh): SATISFIED-WITH-NITS — 0 blocker /
  0 major / 5 minor. Minors: PLAN §6 transitional mode-3 reachability (draft 500
  unreachable; LEVEL_NOT_OPEN 4xx gate fires first) and mode-2 pre-emption by the init
  assert; runbook lease join; runbook names; D-4 resolvable now (execution_workers
  worker_id TEXT PK, 0019:10); DECISIONS packet wording. *(Provenance: the
  orchestrator's prompt mis-named this agent's file REVIEW_W0_ITER2_R2.md, so the
  iteration-2 R2 write overwrote it; the report is reconstructed verbatim from the
  agent's returned message into REVIEW_W0_ITER1_R2.md — incident recorded here.)*
- **Fixes applied by orchestrator (all confirmed findings)**: runbook preflight joins
  corrected (`l.lease_id = r.lease_id`, `w.worker_id`); runbook §5 now lists the exact
  five names from PLAN §5; SCHEMA_MAP FK target `app.execution_leases(lease_id)` +
  worker_id typing resolved via D-4; DECISIONS packet status "not yet sent" + D-4
  resolved; PLAN §6 transitional modes rewritten (dominant init-assert; mode-2 recorded
  as conservative worst-case with the pre-emption noted; mode-3 LEVEL_NOT_OPEN-primary
  + mixed-rows 500 disclosed); test 2b expectations updated.
- **Iteration 2, R1** (general-purpose, fresh): SATISFIED-WITH-NITS — 0 blocker /
  0 major / 5 minors +1 cosmetic; 26/26 spot-checks true; all prior fixes verified
  correct. New minors: unqualified `pg_indexes` tablename in runbook §5 + SCHEMA_MAP §3;
  PLAN "asked once, PENDING" contradiction vs DECISIONS; mode-2 reachability
  overstatement; WAVE_LOG stale "pending"; the misfiled iteration-1 R2 file.
- **Iteration 2, R2** (general-purpose, fresh): **SATISFIED** — 0 blocker / 0 major /
  4 minors +3 cosmetics. Confirmed every previously-fixed item verifiably fixed; no
  new factual errors introduced.
- **Post-iteration-2 folds (orchestrator)**: pg_indexes queries now filter on
  (schemaname, tablename); PLAN/DECISIONS packet wording aligned ("not yet sent");
  mode-2 reachability softened to conservative worst-case; SCHEMA_MAP worker_id row
  cites resolved D-4; iteration-1 R2 report re-homed to REVIEW_W0_ITER1_R2.md.
- **Gate result: PASSED** — two full iterations, four independent review passes, zero
  outstanding blocker/major. Wave 0 closes with the docs commit + push + living PR.

### Wave 0 close-out

- Committed: docs/implementation/DB-4/* (14 artifacts incl. review records) + the
  carried TODO.md ownership commit `1473612`.
- Pushed branch `fix/db-4-event-scoped-state-integrity`; opened the single living
  implementation PR targeting `main` (URL in STATUS.md).
- CI: checked as background; state recorded below per wave when observed.


---

## Wave 1 — coordination contract, decision packet, event-authority design, PG track (IN PROGRESS)

- Owner packet: recorded in DECISIONS.md (not yet delivered — goes with PR #70 body + final report; PR #70 body carries the six questions).
- Archit re-check 2026-12-03: upstream PR #93 still OPEN, head `281b8a6117`, updated 2026-12-02T15:35:04Z — unchanged; ARCHIT_STATUS.md remains valid.
- PostgreSQL provisioned (real binaries): `pip install pgserver` (PG 16.2) → `/home/z/my-project/tools/pg17/bin` (the dev_db.sh PG_BIN discovery path) → `scripts/dev_db.sh` booted the dev cluster on 127.0.0.1:5434 (trust auth; roles pgadmin/app_api/gt_admin/scheduler; DBs `bughunt` + `bughunt_test`), `scripts/migrate.sh` applied the full 25-file chain to both.
- Catalog baseline verified against the LIVE catalog (matching SOURCE_MATRIX exactly): participant_pointers UNIQUE(user_id); participant_progress UNIQUE(user_id, level_no); level_drafts UNIQUE(author_id, level_no); users `ix_app_users_email UNIQUE(email)`; review_items only `ix_app_review_items_submission_id`; gt_revisions only PK + ix_gt_gt_revisions_challenge_version_id; execution_leases only job_id FK/unique; execution_results only job_id FK/unique.
- Baseline tests on real PG (CI_PREPARED_DB=1, PGPORT=5434): flow suite (`test_flow_gates/submissions/auto_submit/repo_lock/uploads`) = **53 passed**; auth/worker/review/participant set (`test_auth`, `test_auth_http_lifecycle`, `test_worker_flow`, `test_worker_auto_submit`, `test_review_claim_release`, `test_participant_public_state`) = **85 passed**. No failures at baseline. (Env delta: local PG 16.2 vs CI postgres:17.)
- `EVENT_AUTHORITY_DESIGN.md` written: the Wave-2 coding contract (flow.py signature table, caller threading obligations, D-2 interim form at the five sites, transitional mitigations, no-change list).
- PR #70 CI at last look: no checks reported yet (docs-only commit; background).

### Wave 1 review iterations (contract: 2 iterations x 2 fresh reviewers)

- **Iteration 1, R1** (REVIEW_W1_ITER1_R1.md): NOT-SATISFIED — 0 blocker / 2 major / 6 minor. Independently reproduced baseline 53+85 passed on a fresh PG cluster. Majors: auto_submit.py:353 mis-specified (must filter by stage event, not tenant); 4 additional unordered LIMIT-1 sites outside the 5-site list (submissions.py:154 tenant-less, challenges.py:27, app/workspace.py:501/572).
- **Iteration 1, R2** (REVIEW_W1_ITER1_R2.md): SATISFIED-WITH-CHANGES — 0 blocker / 3 major / 4 minor. Majors: "SAME shape" wording invites /me SELECT-list replacement (response-shape hazard); same auto_submit:353 spec; workspace_submissions.py:506-520 flow-call block missing from caller obligations. Also independently reproduced the baseline on a fresh cluster.
- **Fixes folded by orchestrator**: §2 rewritten to nine sites with per-site prescriptions (ORDER BY only + preserved SELECT lists; tenant predicate at submissions.py:154; joined form at challenges.py:27; stage-event filter at auto_submit.py:353); §4 extended (workspace_submissions block :500-520); §5 covers the :505 assert; §6 /me SELECT-preservation rule explicit; STATUS PG blocker line removed; D-2 updated to the nine-site form; teammate_view join wording corrected; test raw-SQL mirrors enumerated; pristine-DB precondition added to acceptance evidence.
- **Iteration 2, R1** (REVIEW_W1_ITER2_R1.md): SATISFIED-WITH-NITS — 0 blocker / 0 major / 5 minors + 2 nits; GO. All nine sites verified per-site accurate; both iteration-1 majors verifiably fixed.
- **Iteration 2, R2** (REVIEW_W1_ITER2_R2.md): SATISFIED-WITH-NITS — 0 blocker / 0 major / 6 minors + 3 nits; GO. All traces implementable as written (stage event in scope at :353; Principal.tenant_id available at submissions.py; fenced event traced in workspace_submissions; ORDER BY NULL-safe/total on real schema).
- **Post-iteration-2 folds**: line cites corrected (:500/:505, set_level_status ×3), D-2 nine-site text, teammate_view join count, test-mirror enumeration, PLAN Wave-2 exit site list updated to the nine sites.
- **Gate result: PASSED — GO for Wave 2.** Baseline reproduction precondition (fresh bughunt_test before post-change evidence) recorded in EVENT_AUTHORITY_DESIGN.md §7.

---

## Wave 2 — participant event-context/query integration (CLOSED pending final push)

### Implementation (4 parallel code agents + orchestrator integration)

- [W2-A] flow.py: 9 signatures event-scoped per design §3 (get_pointer/get_pointer_for_update/
  get_level_status/get_all_progress gain event_id; advance_pointer/set_level_status event-scoped;
  init re-read + FlowError NOT_FOUND replacing the assert; defensive INSERT idempotent (bare ON
  CONFLICT DO NOTHING) + one-shot event-scoped re-UPDATE; compute_gate waiting-join and
  teammate_view joins event-keyed). INSERTs keep bare ON CONFLICT DO NOTHING (schema-agnostic).
- [W2-B] levels.py: 24 flow-call sites threaded from member["event_id"]; 7 direct statements
  event-keyed; _member D-2 ORDER BY; GET-draft member capture (:432); draft-save mixed-rows 4xx
  (NOT_FOUND) replacing INTERNAL_ERROR; :479 conflict target untouched.
- [W2-C] auto_submit.py (ptr join keyed to the stage's event; draft lookup event-keyed; scan-time
  member: stage-event filter + D-2 ORDER BY; flow calls threaded), workspace_submissions.py
  (_member_context D-2; two raw FOR UPDATEs event-keyed; :505 assert → 4xx; flow block threaded),
  jobs.py (stage-subquery event key), level_submissions.py (challenge_versions-derived event —
  event_id NOT NULL verified), admin_levels.py (team event + teammate_view), routers/submissions.py
  (tenant predicate + D-2), routers/challenges.py (joined form + D-2), app/workspace.py + routers/
  workspace.py (D-2 ORDER BY only).
- [W2-D] tests: 20 direct flow-call updates (test_worker_flow.py); ~25 raw-SQL mirrors event-keyed
  across 8 files; NEW test_db4_transitional_premerge.py (modes 1+3 incl. mixed-rows leg) and
  test_db4_multi_event_isolation.py (key-gated on the three 0025 constraint names; validated in a
  simulated-keys throwaway DB — 5/6 green, draft leg red until the Wave-5 conflict flip);
  ci.yml flow-and-workers shard entries for both.

### Review iterations (4 fresh-context passes; reports REVIEW_W2_ITER1/2_R1/R2.md)

- **Iter-1 R1** (NOT-SATISFIED: 1 major): auth.py:570 ninth D-2 site untouched (no agent owned
  auth.py); 2 minors (mixed-rows test gap; NOT_FOUND vs draft-conflict family).
- **Iter-1 R2** (NO-GO: 2 majors): same auth.py:570 gap + missing mixed-rows mode-3 leg.
- **Fixes**: auth.py:570 D-2 ORDER BY + comment (SELECT list untouched) applied by orchestrator;
  mixed-rows test added (pointer-in-B + draft-in-A → deterministic NOT_FOUND, A byte-identical);
  NOT_FOUND family deviation recorded in design §5 item 3.
- **Iter-2 R1** (SATISFIED/GO: 0/0/0 + 3 nits): all nine D-2 sites verified ordered; LIMIT-1
  sweep over 67 occurrences — no unordered membership LIMIT 1 remains; independently reproduced
  214 passed + 1 skip on a fresh DB.
- **Iter-2 R2** (SATISFIED/GO: 0/0/4 minors + 2 nits): mode-2 transitional reasoning verified
  (single-event zero regression; old cross-event writes were the DB-4 bug class); lock audit
  clean; D-2 byte-preservation confirmed; minors = flow.py comment imprecision (fixed),
  WAVE_LOG evidence gaps (this entry), docstring nit.
- **Gate result: PASSED — Wave 2 closed.**

### Evidence (fresh bughunt_test, PG 16.2 @127.0.0.1:5434, CI_PREPARED_DB=1)

- Post-fix runs: transitional+auth 44 passed; flow/worker/review/participant 98 passed;
  DB-4-gated/admin/release/security/participant-challenges/submissions/workspace/fence 94 passed
  + 1 expected key-gate skip. Ruff: all checks passed; format clean.
- Baseline comparison: flow 53/53 and auth+worker+review+participant 85/85 reproduced exactly
  post-change (zero regressions), plus the new DB-4 coverage.
- DB state note: the live bughunt_test accumulates seed rows when suites run (R2-iter1 obs);
  every recorded evidence run above was collected on a freshly re-provisioned DB
  (drop/create + dev_db.sh + migrate.sh).

---

## Wave 4 — Devansh-owned schema: migration 0027 (originally numbered 0026 pre-merge) + catalog/upgrade tests (IN PROGRESS)

### Implementation (2 parallel code agents + orchestrator integration)

- [W4-C] `backend/migrations/0027_db4_constraint_hardening.sql` (uncommitted until wave close):
  preflight (4 fail-closed checks with counts) + pg_constraint-guarded adds of
  fk_gt_revisions_challenge_version (RESTRICT), uq_gt_revisions_challenge_version_revision_no,
  fk_execution_leases_worker (RESTRICT, nullable preserved), fk_execution_results_lease
  (RESTRICT, nullable preserved); DROP INDEX gt.ix_gt_gt_revisions_challenge_version_id (F6);
  partial ix_app_review_items_active_queue (priority, created_at, id) WHERE status IN
  ('open','claimed'). Throwaway-DB transcript: 26 migrations apply; catalog verified;
  idempotent re-run clean (NOTICEs only); fail-closed proof (dropped unique + one duplicate
  pair → refusal with count, exit 3, no DDL applied).
- [W4-D] `backend/tests/test_db4_catalog_integrity.py` (11 tests): catalog presence with
  exact definitions (fail-on-pre-fix pre-0026 — proven 9 failed/2 passed on the 25-chain);
  invalid-insert matrix (orphan/duplicate/lease-worker/result-lease reject; NULLs stay valid;
  RESTRICT delete-block proof); schema_migrations bootstrap == migration dir listing; the
  pre-DB-4 upgrade probe (throwaway DB, cutoff < 0026_*, dirty seed → migrate.sh fails closed
  → repair → re-apply, continuity + five objects asserted; drop in finally). ci.yml: added to
  the flow-and-workers shard. Post-0026 verification: 11 passed on a throwaway DB.

### Orchestrator integration (uncovered by either agent — real defects found and fixed)

1. **seed.py reset ordering defect exposed by the FK** (pre-existing latent bug; every test's
   seeded_db fixture calls seed_main(reset=True)): the reset deleted app.challenge_versions
   while gt.gt_revisions still referenced them → 214 ERRORs across suites. Fix: gt DELETEs
   now run BEFORE app DELETEs (child-first order within gt preserved: aliases, locations,
   test_cases, flags, revisions, bugs). No production path deletes challenge_versions
   (grep: seed.py is the only DELETE site).
2. **Pre-existing F-D-06/07 grant drift on main** (adjacent finding, recorded, remediated):
   `0025_level_ticket_results.sql:36` (PR #67) granted ALL on app.level_ticket_results to
   app_api — violating the DML-only invariant test_seed_reset_safety enforces; reproduced on a
   PRISTINE main chain without DB-4 changes. Remediation in 0026: REVOKE TRUNCATE, REFERENCES,
   TRIGGER ON app.level_ticket_results FROM app_api (policy: gt_admin/scheduler keep ALL per
   dev_db.sh). This is required by PLAN §7's regression list (test_seed_reset_safety must be
   green) — an adjacent-finding remediation, not a scope expansion; flagged to the owner.
3. **EXPLAIN evidence (PLAN §5 F9)** on the disposable PG (3200 synthetic queue rows):
   default queue shape (status IN ('open','claimed') + ORDER BY priority, created_at, id LIMIT)
   → **Index Only Scan using ix_app_review_items_active_queue** (the index's target — serves
   the queue); explicit-status shape (status='resolved') → Seq Scan (deliberately outside the
   partial predicate; recorded). Synthetic rows cleaned up after evidence capture.

### Evidence (fresh bughunt_test, full 26-migration chain, PG 16.2 @5434)

- seed/grants: seed reset green; app_api TRUNCATE/REFERENCES/TRIGGER count = 0.
- Full regression: 158 passed + 1 expected key-gate skip (flow/worker/auth/seed/gt-isolation
  + DB-4 suites) and 151 passed (review/participant/admin/release/security/challenges/
  submissions/fence/execution-queue/workspace) = **309 passed + 1 expected skip, 0 failures**.
- Ruff clean. Migration runs under scripts/migrate.sh transactional/advisory-lock contract.

### Review iterations (pending)

### Wave 4 review iterations

- **Iteration 1, R1** (REVIEW_W4_ITER1_R1.md): SATISFIED-WITH-NITS — 0 blocker / 0 major / 4
  minors. Independently reproduced: fresh 26-migration bootstrap; idempotent re-runs; 11/11
  catalog tests on a throwaway DB; seed --reset green; surgical proof of the gt-before-app
  reorder; CI guard simulated 72/72 files referenced; no competing 0026 on origin/main.
  Minors: docstring overclaim; stale "disjoint objects" claims; EXPLAIN matrix incomplete;
  no PG17 observed (CI still not starting — recorded honestly; local evidence is PG 16.2).
- **Iteration 1, R2** (REVIEW_W4_ITER1_R2.md): ACCEPT-WITH-MINOR-CHANGES — GO — 0 blocker /
  0 major / 3 minors. Data-safety verified end to end (preflight fail-closed; NULL rows stay
  valid; NO runtime path deletes workers/leases/challenge_versions — RESTRICT blocks nothing
  live; cross-schema FK graph exactly one edge gt→app; grant REVOKE policy-conformant and
  scoped; probe never touches bughunt_test; advisory locks per-database — no cross-DB
  deadlock). Minors: hygiene-gate token in 0026 header; fixed probe-DB name (local
  concurrency only); missing DECISIONS cross-ref for the REVOKE.
- **Folds applied**: 0026 header reworded (no hygiene-gate token; the tracker item cited
  without it); DECISIONS.md D-5 added (adjacent-finding remediation record — grant drift +
  seed ordering) and 0026 (now 0027)'s comment now cites D-5; RUNBOOK/SCHEMA_MAP/PLAN "disjoint
  objects" claims synced to "DDL-disjoint + the D-5 grant-level touch"; test docstring
  fail-on-pre-fix contract reworded to the observed 9-failed/2-passed truth; EXPLAIN matrix
  completed (claimed_by shape + both admin-count shapes captured — both deliberately outside
  the partial predicate, Seq Scan, as designed and recorded).

### Wave 4 iteration 2 + gate

- **Iteration 2, R1** (REVIEW_W4_ITER2_R1.md): SATISFIED — 0/0/3 minors. Independently
  reproduced the full 0026 lifecycle (fresh chain, five objects byte-exact, fail-closed probe,
  seed reset, invalid-insert matrix). New finding: the earlier WAVE_LOG EXPLAIN note for the
  claimed_by shape was WRONG — review.py stacks claimed_by ON TOP of the default status
  filter, so that shape is INSIDE the partial predicate (R1 observed Index Scan on the
  partial index + filter). Folded: SCHEMA_MAP §6 now records the corrected four-shape
  service-range table.
- **Iteration 2, R2** (REVIEW_W4_ITER2_R2.md): ACCEPT-WITH-MINOR-CHANGES — GO — 0/0/3
  minors. Full reproduction on throwaway DBs incl. double seed reset over live FK rows; the
  9-failed/2-passed docstring claim reproduced exactly. Minors: 0026 header disjoint claim
  (folded — now "DDL-disjoint + D-5 grant touch"), test PG17 pinning wording (folded),
  SCHEMA_MAP EXPLAIN annotation (folded), migrate.sh exit-code wording (migrate.sh exits 1;
  inner psql exit 3 — recorded here).
- **Gate result: PASSED — Wave 4 closed.** Remaining observation items (background, owner
  notified): CI-on-postgres:17 unobserved while Actions are not starting; pre-existing red
  source-hygiene gate on main (7 tracker-file references; this wave adds none after the
  header reword).

---

## Wave 3 — email identity and tenant-aware registration/login (DECISION-GATED — BLOCKED, correctly)

Per SPEC §2/§7 Wave 3 and DECISIONS.md Q1/Q2 status PENDING (owner packet delivered with this
PR; no answers at wave time): this wave stays design/preflight only. The wave's verifiable
deliverables were produced in Wave 0 and remain the complete gated packet:
- `AUTH_EMAIL_BRIEF.md`: current-state record (global `ix_app_users_email`, unscoped
  `lower(email) ... FOR UPDATE` login at auth.py:88 with `.first()` row-dropping), the
  complete user-by-email call-site inventory, tenant resolution options (`app.tenants.slug`
  UNIQUE is the only viable login identifier today), the duplicate/case/NULL preflight SQL,
  the recommended design (tenant-slug login + non-enumerating errors + deploy order: login
  resolution BEFORE the unique index), and the six owner questions.
- No migration was authored for `(tenant_id, lower(email))`; no login/registration code path
  was changed in any wave; nothing activation-adjacent is on this branch (verified by review
  below).
- Blocker recorded in STATUS.md + DECISIONS.md: Wave 3 activation awaits owner Q1/Q2 answers;
  the migration would be numbered `0027_users_email_tenant_unique.sql` at authoring time.

### Wave 3 review iterations + gate

- Iter 1 R1 (REVIEW_W3_ITER1_R1.md): SATISFIED — 0/0/3; leakage audit CLEAN across 18 surfaces
  (only auth.py diff = the /me D-2 ORDER BY; login byte-identical; TODO wording strengthens the gate).
- Iter 1 R2 (REVIEW_W3_ITER1_R2.md): PASS — 0/0/3; packet decision-ready; /me cites drift noted.
- Iter 2 R1 (REVIEW_W3_ITER2_R1.md): SATISFIED/GO — 0/0/4; leakage re-swept CLEAN; folded doc
  edits verified accurate.
- Iter 2 R2 (REVIEW_W3_ITER2_R2.md): SATISFIED — 0/0/4; three records consistent; gate holds.
- Folds: DECISIONS pointer corrections; STATUS next-action refresh; AEB drift note + preamble
  amendment.
- **Gate result: PASSED — Wave 3 closed as correctly-blocked (zero activation-adjacent leakage;
  owner packet complete; activation awaits Q1/Q2 answers).**

---

## Wave 5 — Archit integration + activation (throwaway local branch; his PR #93 still OPEN, head unchanged `281b8a6117`)

### Integration mechanics (per PLAN Wave 5 rules)

- Throwaway branch `tmp/db4-w5-integration` = our `74e920a` + merge of his
  `fix/migration-0003-event-id-uniqueness` @ `281b8a6117`. **Never pushed; not PR head.**
- Merge conflicts resolved per the F7 rules: TODO.md (both hunks preserved: our Devansh
  assignment wording + his "Landed 2026-12-02 migration-0003 slice" note + his attribution);
  levels.py auto-merged with BOTH preserved (our 14 event-scoped predicates + his conflict-target
  flip at :485); ci.yml auto-merged (all four DB-4/flow test files in shards incl. his
  test_flow_uniqueness_event_scope.py).
- Fresh-DB chain on the integration branch: **27 migrations** (0025_event_scoped_flow_uniqueness
  applies before 0025_level_ticket_results — `e` < `l` — and before 0026; all three coexist).

### Activation evidence (the moment the multi-event tests stop skipping)

- `test_db4_multi_event_isolation.py`: **6/6 PASSED** (gate reads event-scoped; drafts
  independent content+version — the leg that was red without his migration; manual submit in A
  leaves B untouched; auto-submit in A leaves B untouched; recovery in A leaves B's pointer).
- `test_flow_uniqueness_event_scope.py` (Archit's own): **7/7 PASSED**.
- Full regression on the integrated state: part 1 = **154 passed** (files: test_flow_gates,
  test_flow_submissions, test_flow_auto_submit, test_flow_repo_lock, test_flow_uploads,
  test_worker_flow, test_worker_auto_submit, test_auth, test_auth_http_lifecycle,
  test_seed_reset_safety, test_gt_isolation, test_db4_catalog_integrity); part 2 = **152 passed
  + 3 failed** (files: test_review_claim_release, test_participant_public_state,
  test_admin_levels, test_release_barrier_and_late_mutations, test_security_dependencies,
  test_participant_challenges, test_participant_submission_responses, test_submission_fence,
  test_execution_queue, test_workspace_service, test_db4_transitional_premerge) where the 3
  failures are exactly the transitional pre-merge tests — the documented retirement path: under
  the new keys the multi-membership user's inserts SUCCEED, so the old-keys 4xx expectations are
  obsolete (PLAN §7 test 2b "retire or fold when the new keys land").
- Retirement implemented on the PR branch: `test_db4_transitional_premerge.py` gained a
  module-level key-gate (queries the three ux_ constraint names; skips with the window-closed
  reason when live). Dual behavior proven: old-keys chain → 4 tests run and pass (pre-merge
  guard intact); new-keys chain → module skip (verified against the integrated DB before
  re-provisioning).

### PR-branch state after Wave 5

- The PR branch stays keyed to the current fork main (old keys): transitional tests guard the
  window; multi-event tests key-gated; conflict-target flip rides his PR (auto-merged cleanly on
  the integration branch — no action needed from us; recorded).
- The integration branch `tmp/db4-w5-integration` is RETAINED locally until the Wave-6
  close-out (it is the reproducible artifact for his eventual merge; never pushed; deleted
  at Wave 6 close). The evidence lives in this file.

### Review iterations (pending)

### Wave 5 review iterations + gate

- Iter 1 R1 (REVIEW_W5_ITER1_R1.md): SATISFIED — 0/0/2 minors (branch-retention wording;
  stray cosmetic on tmp branch). Full from-scratch activation reproduction on a fresh 27-chain
  DB; dual-behavior proof; gate names cross-checked against his SQL.
- Iter 1 R2 (REVIEW_W5_ITER1_R2.md): SATISFIED-WITH-NITS — 0/0/4 minors (ADMIN_URL-first
  hazard; branch claim as-written; partition precision; dead default DSN). Live both-direction
  proofs; honest-claims audit passed.
- Folds: WAVE_LOG retention wording + full file lists; gate DSN made conftest-consistent
  (DATABASE_URL_ADMIN primary, +psycopg stripped, PGPORT/TEST_DB fallback; the ADMIN_URL-first
  branch removed); interim format violation found and fixed (ruff format).
- Iter 2 R1 (REVIEW_W5_ITER2_R1.md): SATISFIED on substance — 0/1 major (the DSN line length
  failing the CI-required `ruff format --check`) + 2 minors. Reproduced the 154/152 partition
  bit-exactly on a faithful integration sim.
- Iter 2 R2 (REVIEW_W5_ITER2_R2.md): SATISFIED — 0/0/2 minors (same format line; record
  stub). Re-verified PR #93 OPEN online, head unchanged; dual behavior re-proved.
- Final folds: ruff format applied (line split; suite re-run 4 passed); this record filled.
- **Gate result: PASSED — Wave 5 closed.** The integration evidence stands: when Archit's PR
  #93 merges, the tree needs NO further DB-4 changes to activate (conflict target flip rides
  his commit; the multi-event tests un-skip; the transitional module retires itself).

---

## Wave 6 — documentation sync, final adversarial pass, close-out

- docs/DATA_MODEL.md synced to the verified branch state: review_items' two indexes (incl.
  the 0026 partial active-queue index + the SCHEMA_MAP §6 service-range pointer);
  execution_leases.worker_id FK (RESTRICT, nullable); execution_results.lease_id FK (RESTRICT,
  nullable); gt_revisions FK + (challenge_version_id, revision_no) unique. Participant keys
  section untouched (rides Archit's PR, which carries his own DATA_MODEL.md update).
- TODO.md DB-4 entry: progress note added (implementation status, living PR #70, blockers
  listed) with the checkbox LEFT OPEN (email identity blocked on owner Q1/Q2; Archit's slice
  rides his open upstream PR #93; attribution wording preserved verbatim).
- STATUS.md: final state recorded below.
- Final verification (fresh bughunt_test, 26-migration chain, PG 16.2): **309 passed + 1
  expected key-gate skip, zero failures** (190 + 119 across the full regression slices incl.
  all DB-4 suites); ruff format --check: 127 files already formatted; ruff check: clean.
- The audit corpus (docs/audit/*) intentionally untouched: it is the frozen historical
  snapshot set; the living records are docs/implementation/DB-4/* per SPEC §9.

### Final review iterations (below)

### Wave 6 review iterations + final gate

- Iter 1 R1 (first dispatch hit the sub-agent turn limit; rerun tight-scope — REVIEW_W6_ITER1_R1.md):
  SATISFIED — 0/0/3 nits (TODO parenthetical wording; "current at final push" phrasing; trailing
  generic gt index line). TODO/DATA_MODEL/STATUS/honesty all PASS.
- Iter 1 R2 (REVIEW_W6_ITER1_R2.md): SATISFIED-WITH-CHANGES — GO after one fold: STATUS.md
  stale final-state (folded); wave-contract audit: 24 review records = waves 0-5 x 4 passes,
  none missing; ownership six-point audit all PASS; canonical five TODO dispositions complete.
- Iter 2 R1 (REVIEW_W6_ITER2_R1.md): PASS — docs-only working tree; fold accuracy verified;
  honesty boundary clean; resuming-agent next action unambiguous.
- Iter 2 R2 (REVIEW_W6_ITER2_R2.md): SATISFIED — all five tight checks PASS; closeable after
  this record + the close-out commit/push + tmp-branch deletion (done below).
- **Gate result: PASSED — Wave 6 and the DB-4 implementation PR close-out COMPLETE.**

## Workstream final state (2026-12-03)

- PR #70 (`fix/db-4-event-scoped-state-integrity` → fork `main`): OPEN, living, complete per
  the plan — 10 commits, waves 0-6, four fresh-context review passes per wave (28 records),
  zero outstanding blocker/major.
- Implemented and verified on the branch: event-scoped participant queries end to end
  (flow.py/levels.py/auto_submit.py/siblings + nine deterministic membership sites); migration
  0026 (gt_revisions FK + revision unique; the two genuinely-missing execution FKs RESTRICT;
  partial reviewer-queue index with EXPLAIN evidence; seed reset-order fix; F-D-06/07
  grant-drift REVOKE); catalog/multi-event/upgrade/transition tests + CI shard wiring;
  final evidence 309 passed + 1 expected key-gate skip, ruff clean, on real PG 16.2.
- Correctly remaining: Wave 3 email identity BLOCKED on owner Q1/Q2 (packet in DECISIONS.md +
  the PR body; zero activation-adjacent code shipped); Archit's migration-0003 slice rides his
  OPEN upstream PR #93 (ownership preserved; integration evidence recorded — the tree needs no
  further change when it merges).
- CI: Actions never started any run for this PR's events (account/plane-side; workflow valid;
  recorded in every status snapshot; no false CI claims anywhere in the corpus).

---

## Continuation session (2026-12-03, post-close-out) — CI-plane forensics and repair

- Context: orchestration resumed in a fresh session; recovery purely from this directory (as
  designed). Branch re-verified: `fix/db-4-event-scoped-state-integrity` @ `7f20946` = origin
  head, working tree clean; PR #70 OPEN, no reviewer comments; waves 0-6 state as recorded
  above; fork main @ `22dadfe4` (base, unchanged); upstream main moved to `a3a86fd`
  (docs-only TODO wording; fork 1 commit behind, no code delta); Archit's upstream PR #93
  still OPEN — upstream tree has NO 0025 event-scoped DDL (verified by tree listing; upstream
  latest = 0024). Upstream TODO a3a86fd says "landed in PR 93" but the PR has not merged.
- CI-plane forensics (re-verified, sharpens the recorded "account/plane-side" suspicion):
  - Fork has ZERO workflow runs since 2026-12-01T21:28:05Z (the newest run across the whole
    repo is the 21:28:05Z CodeQL run, per the full run list; raw API: total_count=0 for
    created>=2026-12-01T22:00Z; last-good-run anchor: commit `2b5bebb` pushed 21:27:54Z)
    despite dozens of push/PR events, incl. PR #67's merge (12-02T20:57Z) and all 11 DB-4
    branch pushes; zero check runs on the DB-4 head sha.
  - UPSTREAM repo runs fine today (CI + CodeQL completed 2026-12-03T00:10:37Z, event
    pull_request) — the failure is fork-account-scoped, not workflow-content-scoped.
  - Workflow file verified at byte level: triggers are proper YAML flow sequences
    (`branches: [main]`, `branches: [main, sidequests-wip]`; hex 5b6d61696e5d). The earlier
    sessions' "ain]" renderings were an ANSI display artifact of the shell pipeline, NOT file
    corruption — the record's "workflow valid" claim stands confirmed at byte level.
  - Diff last-good-run ci.yml (2b5bebb @ 12-01T21:28 run) vs branch version: benign content
    only — additions plus shard-list regroupings (shard lists, steps); no structural trigger
    change. Death window: 2026-12-01T21:28 → 2026-12-02T04:35Z (PR #65's merge push
    produced no run).
  - Repo Actions permissions: enabled:true, allowed_actions:all; all workflows state active;
    repo public (no billing cap applies to public-repo standard runners).
- Repair actions (this session; per the append-CI-improvements-to-same-PR mandate):
  1. Workflow toggle disable→enable performed on CI + CodeQL (post-toggle state: active).
  2. ci.yml gains `workflow_dispatch:` (this commit) so CI can be run manually per-ref
     regardless of webhook event processing — a permanent, minimal escape hatch appended to
     this same PR.
  3. Probe A (event processing): this commit's push = pull_request synchronize event probe.
  4. Probe B (runner/account plane): manual `gh workflow run` dispatch on this branch head.
- Probe results: RECORDED IN THE FOLLOW-UP ENTRY (kept honest and separate from the plan).

### Continuation follow-up — probe results and root-cause conclusion

- Probe A (event processing, post workflow-state toggle): the push of `0f28ef1` (which added
  the `workflow_dispatch:` trigger) created NO run — checked at +60s and via raw runs API.
  Event ingestion remains dead.
- Probe B (manual dispatch): HTTP 422 — "Actions has been disabled for this repository" —
  unchanged by the workflow-state toggle AND by a full repo-level permission cycle
  (enabled=false verified → enabled=true verified).
- Probe C (rerun of an old completed run, a different creation path): the rerun WAS created
  (run `46749153241`, run_started_at 2026-12-03T04:27:18Z) but sits permanently QUEUED with
  zero jobs scheduled (jobs API returns empty; still queued 4+ minutes in). The runner
  allocation plane is dead as well.
- Full repo-level permission cycle performed cleanly (state verified at each step); it has
  no effect on any probe. Workflow states remain "active".
- Root-cause conclusion (combined evidence): GitHub has Actions suspended for this
  account/repo at a plane BELOW repository settings — event ingestion, dispatch and runner
  allocation are all dead while every API-visible setting says enabled, the workflow files are
  byte-verified valid, and the upstream repo (same workflow family) runs healthily today.
  The 422 wording plus the permanently-queued-with-no-jobs pattern matches a billing/payment
  hold on the account (GitHub disables Actions account-wide on failed payment — public repos
  included) or an equivalent account-level support-lifted flag.
- Owner action required (outside code): check github.com/settings/billing (payment method /
  spending limit); if clean, contact GitHub Support to lift the Actions hold. The queued
  rerun `46749153241` is the live canary — when it starts executing, the account is unblocked.
- Standing canaries after this session: queued rerun `46749153241` (auto-executes when
  unblocked); `workflow_dispatch:` now on this PR's ci.yml (manual trigger available the
  moment the account unblocks); push events resume automatically once ingestion returns.
- CI honesty: NO CI execution of the DB-4 branch has been possible from 2026-12-01T21:28Z
  onward (account-level, not repo-fixable). The 309-pass local-PG evidence recorded above
  remains the verification of record; no false CI claims are made anywhere in this corpus.

### Continuation review cycle (fresh-context, review-only)

- R1 (REVIEW_CONT_R1.md): SATISFIED — 7/7 checks PASS, zero blocker/major/minor; two nits
  (unpushed-final-commit note; sandbox-verifiability of runtime-API claims).
- R2 (REVIEW_CONT_R2.md): SATISFIED — red-team pass, zero blocker/major/minor; three nits
  (query-window citation, "additions only" wording, STATUS canary qualifier).
- All five nits folded into this commit (records filed; wording precision applied; the
  session-close push is recorded as itself a fresh ingestion canary).
- Session-close canary result: appended in the final line of this entry before push.
- FINAL LINE (filled post-observation, pre-final-push): the session-close push of `0675ac5`
  created no run at +75s (full run list unchanged; newest repo run remains the 2026-12-01
  21:28:05Z CodeQL run + the permanently-queued rerun) — event ingestion remains dead at
  session close, exactly as the root-cause record states. The final push of this line is
  itself the last canary of the session; a resuming agent re-checks with `gh run list`.

### Merge addendum — PR #70 conflict resolution (2026-12-03, fresh session)

Trigger: PR #70 reported `mergeable: CONFLICTING / mergeState: DIRTY` against `main` (tip
`76d75be`, which had absorbed Archit's PR #93 + PR #99 follow-ups, PR #68/#69 spec merges,
PR #96/#97/#98/#99 CI/e2e/grant work). A throwaway resolution branch `pr70-resolve` merged
`origin/main` into the PR branch head `9d25bd7` with conflict resolution by logic/correctness/
spec (never by side-picking):

- `backend/app/auto_submit.py` (1 hunk): draft-read predicate/param order — adopted main's
  form (`event_id AND level_no` ordering, named binds `{"u","e","l"}`); semantically identical.
- `backend/app/level_submissions.py` (1 hunk): adopted main's explicit-event signature
  `_compute_diff_from_draft(s, user_id, event_id, level_no, challenge_version_id)` — REQUIRED,
  because the auto-merged call sites (`auto_submit.py`, `routers/levels.py`) pass
  `str(member["event_id"])`; the PR's subquery variant would have broken the signature.
  The DB-4 authority comment was adapted (server-derived membership event, never HTTP input).
- `backend/app/routers/levels.py` (4 hunks): adopted main's draft predicate ordering +
  0025 comment; CRITICAL correctness fact: the PR branch's `ON CONFLICT (author_id, level_no)`
  would ERROR under 0025's keys ("no unique or exclusion constraint matching the ON CONFLICT
  specification") — main's `ON CONFLICT (event_id, author_id, level_no)` flip was mandatory.
- `TODO.md` (1 hunk): main had a DUPLICATE DB-4 checklist entry (assignment item + terse
  restatement). Deduped into ONE entry: assignment/scope paragraphs + Archit's landed-facts
  paragraph (0025 via PR #93 + PR #99, attribution preserved) + the PR-70 implementation-status
  paragraph (stale "rides Archit's open PR #93" corrected — it merged).
- Auto-merged verification (3 fresh-context reviewers — R-CODE / R-OVERLAP / R-SPEC, all
  VERDICT: SATISFIED, zero blockers/majors): PR's deterministic D-2 membership resolution
  (replacing main's unscoped `LIMIT 1` anti-pattern in `scan_and_submit`) preserved;
  `flow.py` untouched by main (PR's event-scoped version intact); ci.yml union complete
  (workflow_dispatch + 0025 shard entry + DB-4 shards); seed.py reset-order fix + main's
  quality fixes coexist; 0025 migration + tests byte-identical to main; DATA_MODEL.md both
  syncs coexist; 27-migration chain (two 0025 prefixes coexist by filename in
  `schema_migrations`, per DECISIONS D-3).
- Doc-only follow-ups folded: QUERY_MAP.md merge-status banner, STATUS.md next-action update,
  SOURCE_MATRIX row 8 → RESOLVED, TODO §6 invariant-note supersession pointer, seed reset-order
  attribution fix. AUD-008/AUD-009 checkbox state left exactly as main (PR #69 reconciliation)
  set them — trunk's deliberate reopen respected, not overridden by the merge.
- Known limitation recorded honestly: sandbox lacks psycopg/sqlalchemy, so the full suite
  could not be re-run locally post-merge (pre-merge baseline 309 passed + 1 key-gate skip
  remains the recorded local evidence; py_compile + ast parse + 268-test collection minus
  49 env-missing import errors verified). R-SPEC notes the post-merge count differs
  predictably (multi-event module +6 activated, transitional module self-retires at
  collection) — to be re-measured on provisioned PG by the owner/resuming agent.
- Sidequest manifest disclosure (caught by R2-FINAL, the second fresh-context reviewer):
  the merge's modify/delete case for `organizer/sidequest-flags.json` (main tip `76d75be`
  deliberately untracked the generated hash manifest; PR side never modified it) left the
  working-tree copy behind, which was then staged by the bulk `git add`. Resolved in the
  amended merge commit by deleting the file — main's tip decision honored (CI regenerates
  the manifest via `build_marina_challenge.py --flags-only` before every consumer), no
  regenerated hashes or local fingerprints baked into shared history.

### Second merge + migration renumber (2026-12-03, post-CI forensics)

- The first post-merge push (`bb5cb41`) triggered real CI for the first time since the
  account hold (Actions UNBLOCKED — push/PR ingestion resumed): CodeQL PASSED, but ALL
  nine backend jobs failed identically at the Apply-migrations step: `relation
  "app.level_ticket_results" does not exist` on 0026's REVOKE.
- Root cause (line-number forensics against the generated migrate.sh script + GitHub's
  `refs/pull/70/merge` test-merge `4ceccd4`): upstream main had RENAMED
  `0025_level_ticket_results.sql` → `0026_level_ticket_results.sql` (its duplicate-0025 fix,
  idempotent re-apply documented in its header). The PR's `0026_db4_constraint_hardening.sql`
  then collided on 0026 and — lexicographically ("db4…" < "level_ticket…") — applied BEFORE
  the table-creating `0026_level_ticket_results.sql`, so its fail-closed REVOKE hit a missing
  relation. Semantic conflict, not a textual one: GitHub's auto-merge reported MERGEABLE.
- Resolution by logic/correctness/spec: merged the new main (`9ed58ca`, which also re-closed
  AUD-008/AUD-009 in TODO and added the packaging-flag bootstrap shard) and RENUMBERED the
  DB-4 migration `0026_db4_constraint_hardening.sql` → `0027_db4_constraint_hardening.sql`
  (next free number; content byte-unchanged). All 35 live references updated (TODO, catalog
  test, DECISIONS D-3/D-5, MIGRATION_RUNBOOK, PLAN, SCHEMA_MAP, WAVE_LOG); dated REVIEW_*
  evidence records keep their historical citations. Archit's 0025 untouched, never renumbered.
  DECISIONS D-3 carries the full renumber rationale. (Count correction: the reference
  sweep spanned more than the first-merge 35 — R3-RENUMBER caught seed.py:645 and
  DATA_MODEL.md ×5 among the residues; all folded in the same commit, see the R3 record
  below.)

- R3-RENUMBER (fresh-context reviewer on the renumber commit): CHANGES_REQUIRED → all
  findings folded. BLOCKER: seed.py stale "migration 0026" comment → 0027. MAJORs:
  DATA_MODEL.md five `(0026, DB-4)` cites → 0027; MIGRATION_RUNBOOK §2 chain description
  rewritten (pre-merge → post-rename chain, load-bearing glob-order note); SCHEMA_MAP §4
  ordering diagram rewritten (pre-merge / PR-93-lands / main-renames / DB-4-adds lines +
  load-bearing note); SOURCE_MATRIX "two 0025 coexist" claims corrected (one 0025 + one 0026
  post-rename; cosmetic header item resolved upstream). MINORs: db4 catalog-test
  docstrings/messages re-phrased 0026→0027 (executable logic already used constants);
  PLAN.md authoring-time justification annotated with the renumber addendum; 0027 header
  grant-history comment made accurate (upstream already narrowed the grant to the DML
  quartet — REVOKE is a fresh-bootstrap no-op, belt-and-braces for upgrade DBs). NIT:
  STATUS.md carries the renumber note. Dated REVIEW_*.md records intentionally keep
  historical citations. Chain verified: 0025_event_scoped (Archit) → 0026_level_ticket
  (creates table) → 0027_db4 (hardens grants after) — the CI failure mode is eliminated.

### CI VERIFIED GREEN (2026-12-03, run 47082341253) — supersedes the account-hold record

- The account-level Actions hold is LIFTED: push/PR event ingestion resumed and runs execute.
  The push of the renumber commit (`23f5aea`) triggered the first full CI execution of this
  branch: **CI run `47082341253` = SUCCESS (5m5s), all 15 jobs green** — Backend quality,
  Challenge A/B parity, Frontend quality, Challenge Option B, ALL nine Backend tests shards
  (v3.6-workspace 3m24s, v3.6-execution, participant 4m25s, admin-core, admin-followups,
  evaluator, flow-and-workers 4m45s, auth, pytest+coverage), Source hygiene, gitleaks, and the
  **Backend e2e journey — all 46 checks against the live stack (2m50s)**, including
  Apply-migrations over the full 27-migration chain (0025_event_scoped → 0026_level_ticket →
  0027_db4) and the seed. CodeQL run `47082341246` = SUCCESS (advisory, 3 analyzers).
- PR #70 state after the fix: `mergeable: MERGEABLE / mergeState: CLEAN` — the merge conflicts
  this workstream was opened to resolve are fully resolved and CI-verified.
- Remaining annotations are pre-existing repo-wide warnings, not from this branch: Node.js 20
  runner deprecation on actions/cache, and a React setState-in-effect advisory on the
  pre-existing `src/components/event/ConfirmModal.tsx`.
- This record supersedes the "no CI execution possible from 2026-12-01T21:28Z onward" entries
  above (they were true when recorded; the hold ended between 09:29 and 09:35 UTC today).
