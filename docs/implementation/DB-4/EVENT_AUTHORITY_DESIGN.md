# DB-4 EVENT_AUTHORITY_DESIGN.md — Wave 2 coding contract

The trusted event-authority threading contract for the participant query integration.
Every Wave-2 code agent implements against THIS contract; the orchestrator integrates.
Line cites are from the working tree at commit `bc94980` (post-Wave-0).

## 1. Authority chain (never trust caller input)

```
token → deps.get_principal (deps.py:195-225) → Principal {id, role, tenant_id}   (no event yet)
      → membership resolution (levels.py:_member / equivalents) in Principal.tenant_id
      → member["event_id"]  = TRUSTED event key for every participant-state access
```

- Participant routes (levels.py): the ONLY event authority is the `_member(s, p)` result
  (server-derived from the authenticated user + tenant). `event_id` never comes from a
  request body/param for participant routes.
- Explicit-context overrides (existing pattern, keep unchanged): workspace paths fence on
  `workspace_state.event_id` **verified against membership** (per PLAN §6 F8:
  `_member_context` ordered query is a safety net only, never the primary); admin paths
  take the path `event_id` + `tenancy.require_event_in_tenant` (already enforced).
- Worker/auto-submit paths: the stage row's `event_id` (server-owned) is the authority.

## 2. D-2 interim deterministic membership resolution (all five sites)

Replace unordered `LIMIT 1` with the SAME shape at each site (per-file quirks preserved):

```sql
SELECT tm.team_id, t.name AS team_name, t.event_id, e.tenant_id, e.status AS event_status, ...
FROM app.team_members tm
JOIN app.teams t  ON t.id = tm.team_id
JOIN app.events e ON e.id = t.event_id
WHERE tm.user_id = CAST(:u AS uuid) AND e.tenant_id = CAST(:tid AS uuid)
ORDER BY (e.status = 'live') DESC, e.created_at DESC, t.event_id
LIMIT 1
```

Sites: `levels.py:70`, `routers/workspace.py:70`, `workspace_submissions.py:79`,
`auth.py:570` (`/v1/me`), `auto_submit.py:353` (add the tenant filter there if missing —
see QUERY_MAP T3). Every site gets a one-line comment: `# DECISIONS.md D-2: deterministic
interim pending owner Q3; upgrade path = explicit active-event selection contract.`

## 3. flow.py — new signatures (code agent A owns this file ONLY)

| Function (old → new signature) | SQL change |
| --- | --- |
| `get_pointer(s, user_id)` → `get_pointer(s, event_id, user_id)` | `WHERE user_id=:u AND event_id=:e` |
| `get_pointer_for_update(s, user_id)` → `(s, event_id, user_id)` | same + `FOR UPDATE` (lock predicate includes event_id) |
| `init_participant_flow(s, event_id, user_id)` — signature unchanged | internal reads/writes event-scoped; `assert` (flow.py:129) replaced (§5 below) |
| `advance_pointer(s, user_id, …)` → `(s, event_id, user_id, new_level, new_node)` | lock + `UPDATE … WHERE event_id=:e AND user_id=:u` |
| `set_level_status(s, user_id, level_no, status, *, …)` → `(s, event_id, user_id, level_no, status, *, …)` | event-scoped UPDATE; defensive INSERT (172-186) becomes event-scoped + idempotent (§5) |
| `get_level_status(s, user_id, level_no)` → `(s, event_id, user_id, level_no)` | `AND event_id=:e` |
| `get_all_progress(s, user_id)` → `(s, event_id, user_id)` | `AND event_id=:e` |
| `compute_gate(...)` — already takes `event_id` | the waiting-join (`:326`) gains `AND pp.event_id = :e` (team gate must read the SAME event's progress) |
| `teammate_view(s, team_id)` → `(s, event_id, team_id)` | all five `pp_levelN` LEFT JOINs + the `ptr` join gain `AND pp.event_id = :e` / `AND ptr.event_id = :e` |
| `level_stage`, `require_gate`, `_effective_end`, `is_team_lead` | unchanged |

`init_participant_flow` INSERTs already carry `event_id` and bare `ON CONFLICT DO
NOTHING` (flow.py:107/115/124) — **keep bare targets permanently** (schema-agnostic
idempotency under both old and new keys; PLAN §6 strategy item 2).

## 4. Caller threading obligations

- `levels.py` (code agent B): every `flow.*` call passes `member["event_id"]` (or the
  route's already-derived event); the 7 direct statements (QUERY_MAP T2:
  draft SELECTs :383/:434, PUT conflict path :479-497, recover UPDATE :538, repo-lock
  progress UPDATE :644) gain `AND event_id = :e` from the same member context; `_member`
  result must stop being discarded at :430.
- `auto_submit.py` (code agent C): `_pending_participants` ptr join gains
  `ptr.event_id = stage.event_id`; the saved-draft SELECT (:101) gains
  `AND event_id = :e`; scan-time member resolution (:353) gets the ordered D-2 form;
  every flow call passes the stage's event.
- Siblings (code agent C): `level_submissions.py:110` (draft read for diff — event from
  the submission's stage context), `jobs.py:105` (ptr join gains `ptr.event_id`),
  `admin_levels.py:113` (progress UPDATE gains event predicate from the path event) +
  `:196` teammate_view call, `workspace_submissions.py:496/502` (pointer FOR UPDATEs
  keyed by the fenced `workspace_state.event_id`, cross-checked with membership).
- `seed.py`: already event-passing — verify, don't rewrite.
- Tests/fixtures: update every direct `flow.*` call to the new signatures (QUERY_MAP T4).

## 5. Transitional mitigations (F1 — mandatory with the threading)

1. `flow.init_participant_flow`: replace `assert ptr is not None` with a re-read; when
   still None raise `FlowError("NOT_FOUND", message=...)` (4xx family) — see PLAN §6 mode 1.
2. `flow.set_level_status` defensive INSERT: keep the event-scoped INSERT…SELECT but add
   bare `ON CONFLICT DO NOTHING` + a final re-UPDATE (idempotent under old keys; precise
   under new keys).
3. `levels.put_level_draft` (:485-492): when the event-scoped `FOR UPDATE` finds no row
   after a swallowed insert, raise the existing 4xx draft-conflict family (not
   `INTERNAL_ERROR`) — mixed-rows transitional shape (PLAN §6 mode 3).

## 6. What must NOT change

- Pointer monotonicity (`assert_forward`), lock ordering (pointer lock before stage /
  slow work outside locks), optimistic draft version semantics, transaction boundaries,
  API request/response shapes (additive internal-only change), scoring/publication/audit
  behavior, workspace fence logic, and Archit's `levels.py:479` conflict target (stays
  `(author_id, level_no)` until Wave 5 integration).
- No API route signature changes; no new public endpoints; event_id threading is
  internal (services layer) only.

## 7. Acceptance evidence (recorded in WAVE_LOG by the orchestrator)

- Baseline (pre-change, this wave): flow+submission+repo-lock+uploads = 53 passed;
  auth+worker+review+participant-public-state = 85 passed; real PG 16.2 on 127.0.0.1:5434
  (pgserver-pg16 bundle at ../tools/pg17/bin — PG16 vs CI's 17 noted as environment delta).
- Post-change: same suites green + new `test_db4_multi_event_isolation.py` (key-gated)
  + `test_db4_transitional_premerge.py` (test 2b, not key-gated) added to a CI shard.
