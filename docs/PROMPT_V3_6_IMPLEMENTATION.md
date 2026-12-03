# Execution Prompt: Close the v3.6 Implementation Gap and Open a PR

Status: ready to hand to a standalone cloud coding agent. This is a prompt, not implementation evidence. It points at the repository's own documents instead of restating them. Product: Bug Hunt CTF. Event: Fall Back (Software Development Club, VIT Bhopal University). No em dashes. No restricted organizer material is read, reproduced, or implied by this prompt.

---

## 0. What you are and what "done" means

You are a standalone autonomous coding agent working in a fresh clone of the `bug-hunt-hackathon` repository. You have a shell, the repository, and whatever sub-agent and skill mechanisms your runtime actually exposes. You do not have a human in the loop for routine decisions, and you do not have physical infrastructure, a venue network, target hardware, or an independent human reviewer.

Your mission is to close as much of the **v3.6 implementation gap** as is possible from source, prove it with tests, open a pull request, get exact-head CI green, and then report back with a precise, honest list of what you intentionally did not address and why.

`AGENTS.md` is binding and overrides this prompt on any conflict. The master checklist for your work is `docs/V3_6_REMAINING_WORK.md`, which is the source-verified register of everything still remaining for `docs/v3.6.md`. You will read both, plus `TODO.md`, before writing code.

The single most important rule: **you do not fabricate completion.** The repository's own bar (`docs/V3_6_REMAINING_WORK.md` Section 1) says demos, mocks, stubs, test doubles, local-only output, design notes, and green unit suites alone do not count. Only actual functionality ready for deployment and scaling counts, and every capacity, performance, durability, scaling, and security claim is unverified until measured and independently accepted. You will honor that bar exactly. Missing evidence is a failure, not a pass by narrative.

---

## 1. Mandatory first actions (do these before any edit)

1. Clone the repository and `cd` into it.
2. Run `git status` and record whether the working tree is clean. If there are pre-existing uncommitted or untracked files you did not create (for example a modified `organizer/sidequest-flags.json` or an untracked `docs/v3.6.md`), leave them exactly as they are. Never stage, commit, revert, or delete another person's work.
3. Fetch `origin` and record the exact `origin/main` SHA. Do not assume your local `main` is current.
4. Create a feature branch from the current `origin/main`. Do not work on `main`. Do not rebase, force-push, reset shared history, or overwrite anyone else's branch.
5. Read in full, in this order:
   - `AGENTS.md`
   - `TODO.md` (the live open-work register, including the closed list you must not reopen without new evidence)
   - `docs/V3_6_REMAINING_WORK.md` (your master checklist and the completion bar)
   - `docs/v3.6.md` (the design candidate you are implementing against)
   - `docs/DEVANSH_IMPLEMENTATION_SPEC.md` and `docs/PROMPT_DEVANSH_IMPLEMENTATION.md` (a parallel effort; read so you do not duplicate or collide with it)
   - `docs/audit/issue-registry.md` and the specific audit sections referenced by each remaining-work item you take on
6. Load the project skills before work:
   - `.opencode/skills/be-ambitious/SKILL.md` (apply it, see Section 2)
   - `.opencode/skills/code-review/README.md` and `.opencode/skills/code-review/code-review/SKILL.md` (you will run this before the PR)
   - the specialist review skills under `.opencode/skills/code-review/` as the diff requires them
7. Verify every finding against current source. Audit line numbers and older closure claims may be stale. `TODO.md` currently re-opens `AUD-001` and `AUD-002` while older rows in `docs/audit/issue-registry.md` call them closed. Do not resolve that conflict by picking the convenient sentence. Inspect the live code and tests and use the current `TODO.md` status if the defect still reproduces.
8. Build a baseline matrix before editing: for each item you intend to take, record the TODO or REM id, the current source reproduction, the relevant files, the existing tests, the acceptance assertion, and whether it is code-completable in this environment or blocked on infrastructure, measurement, or an owner decision.

---

## 2. Working style: be ambitious, stay in scope

Apply the `be-ambitious` skill to raise the standard of the work: aim at the outcome (a correct, fair, secure, operable four-level event, not a pile of edits), go to expert depth (work from source, schema, and live contracts, and check the result the way an outside reviewer would), and bring in the range the situation needs (scoring, evaluation, frontend, security, operability). Ambition raises the standard, not your scope or your permissions. Do not expand a routine mechanical edit into a rewrite just to use the skill.

Concrete expectations:

- Work from source, database schema, existing tests, and live API contracts, not assumptions.
- Prefer the smallest architecture that makes ownership boundaries clear and failure modes testable.
- Use sub-agents if your runtime truly supports them, with narrow, non-overlapping file ownership. If it does not, perform the same roles sequentially and label them as independent review passes, not spawned agents. Never invent tool or agent names.
- Do not invent endpoints, columns, manifest fields, config names, tests, or tool capabilities.
- Do not mark any TODO or REM item complete without its acceptance evidence attached in the same commit.
- Do not state that tests, CI, deployment, load, or security checks passed unless you actually ran or observed them for the exact candidate revision.

---

## 3. Scope: what to implement now versus what to report as an intentional gap

The v3.6 register is explicit that completion is 0 percent under the stated bar and that a large share of the remaining work cannot be satisfied from source at all. Your job is to do every part that is genuinely code-completable in a clean cloud checkout, and to report the rest with total honesty. Do not fake the rest, and do not silently skip it.

### 3.1 Implement now (code-completable from source)

Take on the items in `docs/V3_6_REMAINING_WORK.md` that are code changes provable by tests in this environment. At minimum this includes the code side of the hard blockers and component residuals, for example:

- **AUD-002 Level 3/4 artifact scoring (the core blocker).** Wire `kind='level_artifact'` to manifest-backed award units, `claim_award_unit`, and `app.score_ledger_entries` so an accepted artifact produces non-zero, exactly-once points; extend the test-results contract for Level 3 per-ticket results; map the approved Level 4 rubric dimensions into ledger components; reconcile publication and leaderboard totals; prove duplicate delivery cannot double-award. Implement against the real `gt.gt_bugs`/manifest data and the real `app.award_claims` schema. Do not copy the old sample SQL in `docs/audit/remediation/SOLUTIONS.md` (it references a non-existent `gt.bugs` table and an `award_claims.state` column).
- **The P0/P1/P2/P3 code items in `TODO.md` that are not already owned by the Devansh effort**, and the code residuals listed per component in `docs/V3_6_REMAINING_WORK.md` Sections 4, 5, and 7 (for example Component 3 `completion`, exact `@codemirror/*` pinning, removing `@uiw/react-codemirror` and the demo arena from the production graph, removing the legacy parallel autosave/submission path or proving convergence, and the `navigator.clipboard` / `contextmenu` / `recheckClipboardPolicy` residuals).
- **Section 20 harness wiring fixes** that are pure code (for example the `durability_kill.py`, `route_measure.py`, and `wifi_rehearsal.py` contract mismatches with the shipped API, `set_digests` calls, `completeness_problems` gating, and `review_signature` population), so the harnesses are correct and runnable even though you cannot produce a real signed run.
- **Documentation-honesty fixes** for the doc-versus-code conflicts in `docs/V3_6_REMAINING_WORK.md` Section 9, reported and corrected in code and docs rather than silently resolved.

If an item is also marked "Assigned to: Devansh," check the live branch and PR state first. If that work has already landed on `origin/main`, verify it and do not redo it. If it has not, you may implement the code-completable portion, but keep your changes isolated and call out the overlap in your report so the two efforts do not collide.

### 3.2 Do not attempt; report as intentionally not addressed

The following cannot be completed by a cloud agent without infrastructure, physical presence, measurement on target hardware, or a human owner decision. Do not fake them, do not weaken the bar, and do not mark them complete. Record each one in your final report as an intentional gap with the reason and the exact register reference:

- Provisioning a dedicated isolated KVM fallback VM, installing Podman, digest-pinning images, and wiring a separate execution service with worker agent and mTLS (`docs/V3_6_REMAINING_WORK.md` Section 5.1).
- Any measured capacity, performance, scaling, or durability number: the 50-person and 72-person rehearsals, impaired-WiFi runs, `route_measure` cold/warm transfer, `wifi_rehearsal` live drive, `judging_drain` measured drain, `C_exec`, and the Section 14.6 thresholds (Sections 6, 10, 11).
- A real backup, WAL archiving, encrypted base backup, and restore drill with measured RPO/RTO, plus failover (Section 10.3, REM-018, REM-019).
- A real Section 20 evidence run with `operator`, `independent_reviewer`, and `review_signature` in `docs/architecture-evidence/<run-id>/` (Section 6). You may fix the harness code, but you cannot sign a run as an independent human reviewer, and you must not fabricate one.
- The owner decisions O1 through O19 (Section 12). Do not invent approvals. If a code path is gated on an owner decision, leave it gated and report it.
- External security review, secrets rotation rehearsal, and venue network dry run (Sections 6, 10, 11).
- Anything that requires reading restricted organizer material (answer keys, ground truth plaintexts, `organizer/` manifests, `scripts/challenge_content.py`, `hidden_tests`). If a scoring change seems to require reading restricted content, stop and report exactly which restricted file would be needed and why, rather than reading it.

### 3.3 The honest default

When in doubt about whether something is code-completable here, attempt the code, run the tests, and if you cannot prove it in this environment, report it as unverified rather than complete. Under-reporting is safe; over-reporting is a failure.

---

## 4. Guardrails (non-negotiable)

- Follow `AGENTS.md` trust rules. Never place the GitHub token or any secret in source, `.env.example`, shell history, markdown, logs, screenshots, or commit messages. Read a token only from an environment variable or your runtime's secret store.
- Never ship restricted organizer material to participants, the participant API, or any frontend bundle. The leakage lint in `scripts/build_marina_challenge.py` enforces this on rebuild; do not weaken it.
- Do not commit flag plaintexts or encoded fragments. `scripts/flag_hygiene_lint.py` must stay green.
- Keep the engineering invariants in `AGENTS.md` intact: server owns time, state, and truth; ground truth is a separate trust domain; the score ledger is append-only; award claims are unique per (stage, team, award unit); the ordered submission fence; feedback hidden until release; the stable error envelope; forward-only migrations; the frontend design direction and no participant content as HTML; and no fabricated capacity, performance, or security claims.
- "Echelon" is out of scope and must not appear anywhere. The product is Bug Hunt CTF; the event is Fall Back.
- Do not reopen a closed `TODO.md` item without new source or test evidence that the closure condition is false.
- Do not change another person's task assignment. Preserve all unassigned work.

---

## 5. Implementation order

Follow a dependency order, not visual polish:

1. Baseline and matrix (Section 1).
2. Scoring correctness first (AUD-002), because publication, leaderboard, and release depend on it. Prove the pre-fix defect with a failing regression test before you fix it.
3. Evaluator, worker, and reviewer correctness (the code parts of AUD-017, AUD-021, AUD-022, reviewer claim release, condition-based E2E drain).
4. Component residuals (workspace, artifact, editor, clipboard) that are code-completable.
5. Section 20 harness wiring fixes so the harnesses are correct and runnable.
6. Documentation-honesty fixes for the Section 9 conflicts.
7. Update only the docs your behavior changes. Keep TODO and REM discipline: check an item off only in the same commit that proves it, and leave blocked or owner-gated items unchecked with a reason.

---

## 6. Testing gates (run the real ones, do not substitute a count)

Run the repository's actual gates from `AGENTS.md` and record exact commands and results for the exact candidate revision:

- `cd backend && pytest` must pass in full. Do not use a hardcoded test count as evidence. If your environment needs `env -u PYTHONPATH` or a specific virtualenv, use what the repo documents and say so.
- `scripts/e2e_journey.py` needs a running API, worker, and seeded database. If you can stand that up, run it and extend it to use real, non-empty L1/L2 findings and discriminating L3/L4 tests per AUD-002. If you cannot stand up the full stack, run the maximum safe subset, mark the rest unverified, and report the exact missing access.
- `cd frontend && npm run build` must be clean, with no TODO, Lorem, or XXX anywhere. Run `npm test` and `npm run lint` too.
- Add regression tests that assert outcomes (ledger rows, authorization results, visible page, queue state), not tests that merely execute.

If a required service, database, credential, or environment is unavailable, identify the exact missing access, run the maximum useful safe subset, mark the remaining gate unverified, and do not fabricate output or claim completion.

---

## 7. Review, commit, push, PR, CI (follow AGENTS.md exactly)

1. Get a code review before you push. Run the `code-review` orchestrator, then the lenses the diff needs: `review-security`, `review-architecture`, `review-implementation`, `review-tests`, `review-docs-sync`, `review-production-readiness`, and `review-content-quality` if you touched challenge or participant content. Read findings critically, fix only what is real, and re-run the tests after any fix.
2. Commit in small, focused, imperative commits, one logical change each, staging only the files for that change. Never stage another person's pre-existing changes.
3. Push the feature branch to `origin` after each logical unit is green. Pushing is a hard gate, not a final optional step.
4. Never rebase or force-push. If a push is rejected because the remote advanced, stop and report the exact blocker. Do not rewrite shared history.
5. Open a pull request. Make sure exact-head CI is green on the pushed commit. A green run on an earlier SHA does not count. If CI is red, fix it and push again.
6. Do not report completion until the branch is pushed and exact-head CI is green. If you cannot push (auth, scope, connector limits), commit locally if permitted, preserve the branch and diff, and report that the hard push and CI gate is blocked. Do not claim the task is done.

---

## 8. Final report (this is the deliverable you owe)

When you are finished or blocked, produce one concise, evidence-rich report with these sections. The "intentionally not addressed" section is the whole point of this task, so make it complete and specific.

### A. Overall status
- Complete, partially complete, or blocked.
- Feature branch and exact commit SHA.
- PR link.
- Exact-head CI link and status.

### B. What you implemented
- One line per item: id, what changed, the file paths, the acceptance test and exact command, and the evidence (test output or log).

### C. Verification
- Backend `pytest` result with the exact command.
- Frontend `npm test`, `npm run lint`, `npm run build` results.
- E2E journey result, or the exact reason it could not run.
- Code review outcome and any findings you accepted or rejected.

### D. Intentionally not addressed, and why
For every v3.6 item you did not complete, state:
- the id and register reference (for example `docs/V3_6_REMAINING_WORK.md` Section 5.1, or a REM number, or an O-number);
- the category of blocker: infrastructure, physical measurement, human independent review, owner decision, or restricted material;
- exactly what would be required to close it;
- confirmation that you did not fake, weaken, or silently skip it.

This section must leave a reader with full visibility into what is still missing.

### E. Remaining risks and subpar areas
- Every known issue left open, especially unassigned TODO tasks, the evaluator process and credential split (REM-002), Option B certification, production scoring policy gaps, load and backup and restore, secrets and venue rehearsal, and any review finding you did not fix.
- Anything you see room to improve but intentionally did not implement, so the next person can pick it up.

### F. Honest limitations
- State plainly what you did not test, deploy, measure, or get approved. Do not claim a live deployment, load test, backup restore, or event rehearsal that you did not perform.

---

## 9. Final instruction

Start with the current-`origin/main` inventory and the baseline matrix. Build the scoring contract before the UI or publication depends on it. Prove every score through the append-only ledger and the published result. Do all the code-completable work with expert depth, run the real gates, get a real review, push, open the PR, and get exact-head CI green. Then report with brutal honesty about what is done, what is not, and why, so the owner has complete visibility into the remaining v3.6 gap. Do not optimize for files changed, agents spawned, tests counted, or a green build alone. Optimize for a correct, fair, secure, operable event, and never fabricate evidence to get there.