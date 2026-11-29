Status: created 2026-11-25 for the four-level event flow branch; updated
2026-11-28 for the challenge expansion

# Known Gaps and Owner Decisions

Everything the four-level flow needs that cannot be decided by an agent.
Each item lists whether it blocks marking the event READY (the readiness
checklist in the admin console and `docs/ONE_SHOT_ACCEPTANCE_CRITERIA.md`
enforce the blocking ones).

## Deviation recorded with the expansion (2026-11-28)

- The spec's tree layout (section 2.3) places `agent/` and `REPAIR_SET.md`
  inside the participant tree. The repo file routes gate by level number
  only, so in-tree workspace materials were readable from Level 1 - a
  content leak the review confirmed. They are now excluded from the
  generated tree and delivered through the level-gated Level 3 brief
  (`organizer/l3-workspace-brief.md`, embedded in the Level 3 explain text).
  Accepting this layout change is the recorded owner decision; the spec
  sections 2.3/6.1 should be amended accordingly at the next spec revision.

## Landed in the challenge expansion (2026-11-28)

- The level-scoped ground-truth filter (former gap 2 dependency) is in:
  `gt.gt_bugs.level` (migration 0010), seeded from the generated manifest and
  filtered in `evaluator_level._candidates_for_version`. The expanded Option A
  catalog (22 award units) can be seeded into one challenge version safely.
- Option A parity gap closed by the generated two-tree pipeline
  (`challenge-app/` + builder + `organizer/` manifests); Option B (Marina)
  remains a fixture and still blocks READY (item 3 below).
- The coding-agent rules, prompt template and handoff draft for Level 3 ship
  inside the workspace (`agent/`), and the side quest pack + HMAC flag
  manifest are generated (`organizer/sidequest-pack/`); the AI-rules
  amendment and side quest cap remain owner decisions below.

## Blocking before READY (event-critical)

1. Production schedule. The seed ships synthetic level windows (minutes) that
   are clearly labeled. The real 6 December 2026, 180-minute schedule must be
   configured per level (stage windows) and rehearsed. 
   Owner decision: Add ability to schedule and plan the event ; during the even admin must have the ability to reduce or increase the timing of each level . the full even must be planned out by the admin along with questions, solutions, marks, scores, etc .  
2. Final per-level score weights, tie-break and penalty policy. Dev defaults
   are provisional and labeled; the baseline forbids inventing production
   weights. 
   Owner decision: approve the policy; blocks score finalization; Admin must have the ability to alter the ability to alter the scores .
   and publication.
3. Final A/B challenge repositories with equivalent ground truth and hidden
   tests. The shipped Option A (Marina) and Option B (Marina) are
   development fixtures. Two independent reviewers must certify equivalence
   (difficulty, bug count, severity distribution) before READY. 
   Owner decision: supply or approve final packages; blocks READY.
4. Level 3 side-quest definition. The level is wired end to end but the side
   quest content is organizer input. 
   Owner decision: allow the admin or organizers to add the side quest , side quests are implanted in both Marina, Marina they will be part of repo ; blocks
   READY.
5. Level 4 test/documentation rubric and reviewer allocation. The review
   flow exists; the rubric weights are configuration. Owner decision:
   approve rubric; blocks READY.
6. Lead-no-lock policy. `levels.lead_no_lock_policy` supports `manual`
   (dev default) and `auto_after_grace_s`. 
   Owner decision: choose the
   production policy and default option; blocks READY.
7. Load test at the expected headcount. The platform caps (50 participants /
   12 teams) are provisional (ADR-011); the four-level endpoints add polling
   surfaces that should be included in the next load-test run. 
   Owner decision: confirm expected teams x participants and run the profile;
   blocks READY.
8. Runner approval. Run stays disabled (ADR-010). If Run is wanted for
   Levels 3-4, an isolated runner design and capacity review must pass.
   Owner decision: approve ; blocks READY Run is
   expected on event day for level 3 and levle 4.

## Non-blocking (tracked, with owners)

9. Frontend concept selection. PRs #16, #17, #18 (recreated concepts) remain
   mutually exclusive alternatives; the owner picks one and funds its
   four-level adaptation (the backend keeps every v1 endpoint stable, so all
   three still run today). PR #19 (rebuild-base) is the shared baseline.
10. Fork PR #15 (landing-page contribution) cannot be reopened or recreated
    until the fork syncs with the rewritten main; recovery note is posted on
    the PR.
11. E2E journey extension for the four-level loop (scripts/e2e_journey.py
    covers the v1 loop; the flow test suite covers the four-level loop
    in-process).
12. IndexDB/local persistence and Monaco workspace behavior for Levels 3-4
    live in the frontend concepts; the server draft API they need
    (`GET/PUT /v1/levels/{n}/draft`, artifacts, computed diff) is shipped.
13. Credential delivery stays manual: the platform sends no email and has no
    invite or reset tokens; administrators hand initial and reset passwords
    to account holders directly. Unchanged from v1.

## What was deliberately NOT built in this branch

- No production answer keys for Option B beyond the clearly labeled fixture
  manifest in `backend/seed.py` (the fixture mirrors Option A's structure so
  both options can be exercised; it is not event content).
- No runner implementation (the endpoint answers RUNNER_UNAVAILABLE by
  design; see EVENT_FLOW.md section 8).
- No AI assessment integration (DEC-13 unchanged).
- No new frontend implementation: the three concept PRs plus the rebuild-base
  PR cover frontend alternatives; merging one is an owner decision.
