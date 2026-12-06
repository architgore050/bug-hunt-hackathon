# Manual scoring backup

Status: implemented (event-day fallback). Last updated: 2026-12-06.

Use this only when the automated scoring pipeline cannot be trusted. The
normal path is automated scoring; manual mode is the reversible backup.

## What the mode does

`app.events.scoring_mode` is event-scoped:

- `automated` (default): report submissions go through the evaluator.
- `manual`: the evaluator routes report submissions (`bug_report`,
  `level_report`) to human review with reason `manual_scoring` instead of
  matching, auto-accepting or running any model-assisted assessment. CTF flag
  verification stays automated because it is an objective code check.

Switch the mode on the Manual scoring page (organizer or admin, fresh
step-up, reason required). The admin console shows a persistent MANUAL
SCORING banner and chip while the event is in manual mode.

## Scoring by hand

1. Open Manual scoring, pick the event, switch to manual.
2. Select a submission. The page shows the participant report as plain text,
   the submission's own matched bug code and its ledger history. Ground truth
   is not exposed here; Level 3/4 award units come from the frozen stage
   config.
3. Append an entry:
   - `award`: positive points for one award unit and component
     (`functional_test`, `code_review`, `evidence_report`).
   - `penalty`: negative points on the penalty component.
   - `adjustment`: a signed total with no award unit.
   Every write needs a reason and a fresh step-up.
4. To undo a score, enter a reversal reason and reverse the entry. The
   reversal is a new ledger row that points at the original; nothing is
   edited or deleted.

## Guardrails

- Scores are only accepted while the stage is active, paused, ended or
  evaluating, and before results are published. After publication the
  correction path is a reversal, which queues a public leaderboard refresh.
- The stage `max_points` ceiling (when the stage config defines one) and the
  documented penalty fraction are enforced. A frozen award unit's base points
  cap an award (Level 3/4 repair tickets). Exceeding a cap requires the
  explicit override checkbox plus a reason of at least 10 characters; the
  entry note is prefixed `[OVERRIDE]` and the audit row keeps the cap context.
- Award and penalty kinds are validated separately: an award is positive and
  uses a scoring component, a penalty is negative and uses the penalty
  component.
- Writes are idempotent through the `Idempotency-Key` header. A replay returns
  the original entry; the same key with a different body is a conflict. An
  award unit/component can only be paid once per submission (database unique
  index); reverse the original before paying it again.
- Every entry and reversal is written to the audit chain with the actor,
  reason and ledger entry id. The page's audit table is the read-back.

## Verification

`backend/tests/test_manual_scoring.py` covers the mode switch, manual award,
reversal, caps and override, step-up, tenant isolation, idempotency and the
publication barrier. The frontend build and backend lint/tests are the merge
gates.
