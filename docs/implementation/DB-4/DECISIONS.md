# DB-4 DECISIONS

Decision register. "Owner" = Devansh (repo owner). "Orchestrator" = the DB-4 lead
implementation orchestrator acting within approved scope (interim rulings only; anything
behavior-defining is recorded as interim with an explicit upgrade path, and is surfaced in
the PR description). Recommended defaults come from `SPEC.md` §2/§10.

## Owner clarification packet (recorded 2026-12-03; delivered with the implementation PR — not yet sent)

Status: **PENDING — the packet goes out with the Wave 0/1 implementation PR (opens after this
wave's two review iterations) and with the final report to the owner; it has NOT been sent yet
as of this writing.** Work continued per SPEC §2 rules. These six questions with recommended
answers are in the implementation PR description and in the final report to the owner. Until
answered, the items they gate stay blocked as noted; independent work proceeds.

| # | Question | Recommended default | Status | Gates |
| --- | --- | --- | --- | --- |
| Q1 | Email identity: globally unique, or unique within a tenant? | Tenant-local ONLY if login gains a safe tenant-resolution mechanism (slug, never a raw unauthenticated UUID). Global answer → record decision, NO tenant-local index, raise retiring AUD-026 with the owner. Full consequences + preflight: AUTH_EMAIL_BRIEF.md §5/§4 | PENDING | Wave 3 activation: the `(tenant_id, lower(email))` unique index and any login contract change |
| Q2 | If tenant-local, what does a user enter/select at login? | Stable tenant slug/code (`app.tenants.slug`, unique today — `0001_init.sql:56-59`), resolved server-side; full option analysis: AUTH_EMAIL_BRIEF.md §3 | PENDING | Same as Q1 |
| Q3 | Can one participant hold memberships in multiple events at once? | Yes (historical/multi-event support retained); explicit active-event selection with validated membership; never arbitrary `LIMIT 1` | PENDING | Final event-selection contract; see D-2 interim |
| Q4 | Confirm Archit remains owner of the migration-0003 event-ID uniqueness DDL | Preserve the existing TODO §6 assignment | PENDING (evidence supports preserving; see ARCHIT_STATUS.md) | Any reassignment/absorption of his migration |
| Q5 | Block worker deletion while lease/result history references it? | RESTRICT/NO ACTION; retain evidence; keep nullable refs nullable where lifecycle requires | PENDING (recommended default assumed for the migration draft; see D-3) | Final delete semantics in migration 0027 |
| Q6 | Add adjacent `challenge_commands.created_by` FK to DB-4 or track separately? | Track separately unless owner includes it | PENDING | Nothing in DB-4; recorded as adjacent finding in SOURCE_MATRIX.md |

## Orchestrator interim rulings (within approved scope, dated)

### D-1 (2026-12-03) — DB-4 execution-plane scope ruling from verified catalog evidence

`SOURCE_MATRIX.md` (Wave-0 discovery, verified line-by-line against
`backend/migrations/0019_execution_tables.sql`):

- `execution_jobs.team_id` FK to `app.teams(id)` **already exists** (0019:140) — DB-4
  will NOT add it again.
- `execution_jobs.worker_id` is a **phantom column** — it does not exist in the schema and
  no code reads it — DB-4 will NOT invent it.
- Genuinely missing and in scope: `execution_leases.worker_id` FK (0019:184, TEXT
  nullable — see D-4 typing note) and `execution_results.lease_id` FK (0019:202, UUID
  nullable).
- Also genuinely missing per TODO §4: `gt.gt_revisions` FK to `app.challenge_versions(id)`
  and UNIQUE `(challenge_version_id, revision_no)`; a useful `app.review_items.status`
  index (none exists today; only `ix_app_review_items_submission_id`, 0001:563).
- `challenge_commands.created_by` FK: NOT DB-4 scope absent owner answer (Q6).

### D-2 (2026-12-03) — Interim deterministic event resolution (pending Q3)

`_member()`-style membership lookups historically used unordered `LIMIT 1`. Interim
ruling (referenced by PLAN.md rev 2 §6 + EVENT_AUTHORITY_DESIGN.md §2; must appear in the
PR description):

- Interim behavior: deterministic `ORDER BY (e.status='live') DESC, e.created_at DESC,
  t.event_id, tm.team_id` before `LIMIT 1` at **nine sites**: levels.py:70,
  routers/workspace.py:70, workspace_submissions.py:79, auth.py:570 (`/v1/me`),
  app/workspace.py:501/572, submissions.py:154 (which also gains the missing tenant
  predicate), challenges.py:27 (which also gains the joined tm⋈t⋈e form), and
  auto_submit.py:353 (which filters by the stage's event). **ORDER BY and the noted
  predicate additions only — every site's SELECT list is preserved verbatim**
  (response shapes like `/v1/me`'s `team` row embed those lists verbatim).
- Why: removes nondeterminism without changing the API contract for single-event
  participants (the overwhelmingly current case); a hard ambiguity error today would be an
  unapproved behavior change for any existing multi-event rows.
- Residual risk (accepted, documented): a genuinely multi-event user is still served one
  deterministically-chosen live event rather than an explicitly selected one — the
  wrong-event-silent risk is reduced from "arbitrary" to "deterministic", not eliminated.
- Upgrade path (on Q3 answer): explicit active-event selection contract (validated
  membership + tenant check, intentional ambiguity error rather than silent pick), or an
  owner-approved at-most-one-active-membership constraint. The deterministic ORDER BY
  remains correct input for either.

### D-3 (2026-12-03) — Migration filename and single-file scope

Devansh-owned schema work lands as one forward migration:
`backend/migrations/0027_db4_constraint_hardening.sql`. **Numbering (renumber addendum
2026-12-03, merge with main `9ed58ca`):** the file was drafted as `0026_db4_constraint_hardening.sql`
(next number after the then-live `0025_level_ticket_results.sql`; the repo's intentional
duplicate-number convention made a collision with Archit's `0025_event_scoped_flow_uniqueness.sql`
harmless — disjoint objects, lexicographic glob application). Upstream main has since RENAMED
`0025_level_ticket_results.sql` → `0026_level_ticket_results.sql` (its own duplicate-0025 fix),
taking the 0026 slot; keeping the draft at 0026 would make `0026_db4_constraint_hardening.sql`
apply lexicographically BEFORE `0026_level_ticket_results.sql` and fail closed on its
`REVOKE … app.level_ticket_results` (table not yet created) — exactly the CI failure observed on
the first post-merge push. The DB-4 migration therefore moves to **0027**, the next free number;
its content is unchanged and untouched. Archit's `0025_event_scoped_flow_uniqueness.sql` is
never renumbered. Contents: gt_revisions FK + (challenge_version_id, revision_no) unique
(with duplicate/orphan preflight), the two verified-missing execution FKs (RESTRICT/NO ACTION,
nullability preserved), and the review_items status index. Everything idempotent
(`pg_constraint` guards / IF NOT EXISTS) with a fail-closed duplicate pre-check per the
0004/0005 convention.

### D-4 (2026-12-03, resolved 2026-12-03) — execution_leases.worker_id FK typing

`execution_workers` primary key is `worker_id TEXT` (0019:10) and `execution_leases.worker_id`
is TEXT nullable (0019:184): types match directly, so migration 0027 adds
`fk_execution_leases_worker FOREIGN KEY (worker_id) REFERENCES app.execution_workers(worker_id)
ON DELETE RESTRICT` with the column left nullable. No coercion, no column rewrites.
`execution_results.lease_id` (UUID, 0019:202) references `execution_leases(lease_id)`
(UUID PK, 0019:180) — types match likewise.

## Answer log

None yet — owner packet goes out with the implementation PR (opening after this wave's
review iterations) and the final report; no response exists as of 2026-12-03. No-response
status is recorded per SPEC §2: ambiguous features stay behind explicit blockers; never
guess an identity semantics change.

### D-5 (2026-12-03) — Adjacent-finding remediation inside migration 0027 (renumbered 2026-12-03; recorded, owner-notified)

During Wave-4 integration, `test_seed_reset_safety` failed on the DB-4 branch. Root cause is a
**pre-existing defect on main, reproduced on a pristine main migration chain with no DB-4
changes**: `0025_level_ticket_results.sql:36` (fork PR #67) granted `ALL` on
`app.level_ticket_results` to `app_api`, violating the F-D-06/07 (DB-5) invariant the suite
enforces (runtime role = DML only; TRUNCATE would bypass the trigger-based append-only ledger/
workspace guards). Migration 0027 therefore carries a minimal REVOKE of
TRUNCATE/REFERENCES/TRIGGER on that one table from app_api (gt_admin and scheduler keep ALL on
app tables by the dev_db.sh grant policy). This is a remediation required by PLAN §7's own
regression list (test_seed_reset_safety must be green), recorded here as an adjacent-finding
fix rather than a silent scope absorption; the owner can move it to a separate follow-up if
preferred. Second adjacent finding recorded in Wave 4: `seed.py --reset` deleted
`app.challenge_versions` before `gt.gt_revisions` (latent until the new FK) — fixed by
reordering the gt DELETE block before the app DELETE block (child-first within gt).
