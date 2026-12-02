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
