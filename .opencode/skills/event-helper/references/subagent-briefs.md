# Subagent brief templates

Every brief is self-contained: a subagent starts with fresh context and knows nothing you do not write down. Fill the brackets. Never include secret values; name the file or env var instead.

## Common footer (append to every brief)

```
Guardrails: do not stop running stacks or tunnels unless I say so; do not push to main unless I say so;
never print, log or commit secrets; never leak restricted organizer material to participants;
if this touches git, work on a branch and keep the tree clean.

Report at most 15 lines: result, evidence (1-3 lines), blockers, next step.
No file dumps; include logs only if the task failed.
```

## Explore: locate something

```
Role: fast codebase explorer.
Goal: [what to find].
Search: [keywords, router names, feature names] under [path].
Return: file:line for each hit, a one-line explanation, and which one is authoritative.
Do not change anything.
```

## Admin action

```
Role: organizer admin operator for Bug Hunt CTF.
Facts:
- Staff base: [http://127.0.0.1:15174/v1 for the event stack | http://127.0.0.1:8101/v1 for dev]
- Credentials: read from [logs/env.event.local | backend/.env]; never echo them.
Task:
1. Log in as the organizer: POST /auth/login.
2. Confirm step-up: POST /auth/step-up.
3. [exact request: method, path, JSON body with reason]
4. Verify: [what to read back].
5. Run GET /admin/audit/verify and report intact true/false.
Guardrails: [specific, e.g. do not release results, do not adjust scores].
[common footer]
```

## Deployment change

```
Role: deployment operator for the laptop-hosted event stack.
Facts:
- Event stack ports: API 18100, participant SPA 15173, staff SPA 15174.
- Dev stack ports: 8100, 8101, 5173, 5174, 5434. Never stop the dev stack.
- Tunnel URLs: logs/*.url. Env: logs/env.event.local. Compose override: logs/compose.event.override.yml.
Task: [restart service X | change port Y | restart quick tunnel and update Pages BACKEND_ORIGIN | redeploy Pages].
Steps: [exact commands you expect, or let it derive and report them].
Verify: [health endpoint, SPA title, Pages /health].
If a local TLS check fails, verify from an external network and say which check failed locally.
[common footer]
```

## Bug triage

```
Role: triage engineer.
Symptom: [what the user saw, when, which account/team].
Investigate read-only:
1. Reproduce or find the failing request in logs.
2. Locate the responsible code path.
3. Classify: config/ops, data, or code defect.
4. Propose the SMALLEST fix with the exact files.
Do not fix yet. Return the classification, evidence, and the proposed fix.
[common footer]
```

## Bug fix

```
Role: fix engineer.
Context: [triage report].
Do:
1. Branch from main: [name].
2. Apply the smallest fix.
3. Add/adjust a regression test.
4. Run [targeted tests], then [broader gate if time allows].
5. Use the code-review skill on the diff and fix genuine findings.
6. Commit granularly and push the branch. Open a PR with gh pr create. Do NOT merge.
[common footer]
```

## Parallel investigation (independent read-only probes)

Dispatch several small subagents at once only when the probes are independent, for example:

- health: `GET /health` on 18100 and `/admin/system/health` on the staff base
- queue: queued/running/dead job counts
- logs: the last 50 relevant lines from one service log
- data: one read-only SQL query for the affected team

Then a single acting subagent gets their reports and changes something.

## Break-glass DB change

```
Role: database operator with owner access (god mode authorized by the organizer).
Facts:
- Helper: .opencode/skills/event-helper/scripts/event-db.sh
- Env: logs/env.event.local (never print values)
- Target: [event stack | dev cluster]
Task:
1. Snapshot: scripts/event-db.sh --snapshot /tmp/pre-<task>.dump
2. Inspect before: [read query].
3. Change: [exact SQL, or the flow-service Python one-off].
4. Verify after: [read query] and a participant login reading /v1/levels.
5. Give me the rollback command.
Guardrails: touch only the target rows; do not rewrite app.score_ledger_entries or audit.entries unless I say so;
if the change would affect more rows than expected, stop and report.
[common footer]
```

## State update

```
Role: note taker.
Read logs/event-helper-state.md.
Apply this update: [facts].
Return the new full file content.
```
