Status: operator and engineering reference as of 2026-12-06. Verified against `backend/app/routers/admin.py`, `backend/app/deps.py`, `backend/app/role_matrix.json`, `backend/app/walkin.py`, `backend/app/flow.py`, `backend/app/auto_submit.py`, `backend/app/tenancy.py`, `backend/app/routers/auth.py`, `frontend/src/pages/admin/WalkInRegistration.tsx`, `frontend/src/StaffApp.tsx`, `frontend/src/staff/chrome.tsx`, `frontend/src/admin/AdminShell.tsx`, `frontend/src/admin/SelectedEvent.tsx`, `frontend/src/lib/guards.ts`, `frontend/src/components/StepUp.tsx`, `deploy/nginx-staff.conf`, `Dockerfile`. No capacity, performance or security number in this document is a measured guarantee; the enforced caps are read from the event row and `settings` at runtime.

# Last-minute and on-the-day (walk-in) registration

A staff member at the registration desk can add a walk-in participant to an
existing team, or create a new walk-in team, minutes before the event starts
or on the day. This is a staff operation; it is not open to participants and
not open to unauthenticated callers.

## 1. Who may register (permission model)

**Any staff role**, not only admins. The model already has four roles
(`backend/app/security.py::_STAFF_ROLES`): `reviewer`, `organizer`, `admin`
are staff; `participant` is not. There is no separate "registration desk"
role; the smallest staff role (`reviewer`) is sufficient.

Authorization is **server-side only**. The frontend hides controls, but that
is convenience, never a security boundary.

- **Data-driven role matrix (DEC-6).** The action `participant.register` is
  listed in `backend/app/role_matrix.json` under `actions`. Today it maps to
  `["reviewer", "organizer", "admin"]`. The file is loaded and validated once
  at process boot (`backend/app/deps.py::load_role_matrix`, fail-closed
  `RoleMatrixError`); a malformed matrix or a code path requiring an action
  the matrix does not define refuses to start. **Permissions are not
  live-editable**: change `role_matrix.json`, then restart every API/worker
  process. To grant a future staff role, add it to `KNOWN_ROLES` and list it
  under `participant.register`. A participant can never satisfy this action:
  the staff portal rejects participant tokens at `get_principal`.
- **Fresh step-up on the caller's own session.** Both walk-in endpoints
  require `walkin_step_up_verified` (`backend/app/deps.py`): the caller's
  server-resolved role must be in the `participant.register` set AND the
  caller's own `app.sessions.step_up_at` must be within `STEP_UP_WINDOW_S`
  (300 s, five minutes), re-read from the database and compared against the
  **DB clock** on every call (REM-003). Step-up is `POST /v1/auth/step-up`
  with the caller's own current password; it writes `step_up_at` on the
  caller's session row only, is audited (`auth.step_up`), and is
  rate-limited. A staff member cannot borrow another session's step-up; a
  participant cannot use staff step-up. Without fresh step-up the server
  returns `403 ADMIN_STEP_UP_REQUIRED`. Authorization and step-up run
  **before** body validation and tenant checks, so an unauthorized or
  not-stepped-up caller cannot probe input validity or object existence.
- **Identity from the token, never the body.** `tenant_id`, `role`, actor id
  and session are server-derived from `app.users` / `app.sessions`
  (`get_principal`, REM-001). No request field can widen scope or impersonate.

The destructive roster operations are **not** part of walk-in registration
and remain admin-only with their own fresh step-up:
`PATCH /v1/admin/events/{id}/participants/{user_id}/team`,
`DELETE /v1/admin/events/{id}/participants/{user_id}`,
`POST /v1/admin/users/{user_id}/password-reset`. Creating events, staff
accounts, and reading the participant roster remain organizer/admin. A
reviewer can read tenant events and teams only to populate the picker.

## 2. Endpoints

All under the **staff API** (`app.staff_app`, `admin_api` + `gt_author`
credentials in the three-service split, REM-002); tenant-scoped; error
envelope from `backend/app/errors.py`.

| Operation | Endpoint | Notes |
| --- | --- | --- |
| List events (picker) | `GET /v1/admin/events` | Any staff role; tenant-scoped; `status`, `limit`, `cursor`. |
| List teams | `GET /v1/admin/events/{event_id}/teams` | Any staff role; event-scoped; **join codes never returned**. |
| Create walk-in team | `POST /v1/admin/events/{event_id}/teams` | Staff + fresh step-up. Body `{name}` (string, 2..120). Server enforces event `max_teams` under an event-row `FOR UPDATE` lock; `max_teams` reached -> `VALIDATION_ERROR`. Returns `201 {team_id, join_code}`. `join_code` is a fresh random 8-hex-char code returned once to the registering staff member; hand it to the participant privately. `team.created` audit. No event-status restriction: usable minutes before or on the day. |
| Register walk-in participant | `POST /v1/admin/events/{event_id}/participants` | Staff + fresh step-up. Body `{email, name, team_id}`. Returns `201 {participant_id, email, team_id, password_setup_required}`. |

### Registering a walk-in participant: validation and semantics

- `email`: RFC 5322 `EmailStr`, stored lowercased; per-tenant uniqueness
  (existing account lookup is tenant-scoped). An email already belonging to
  a **non-participant** account, or to a participant already in a team in
  this event, -> `VALIDATION_ERROR` (use admin-only team reassignment
  instead). An existing participant not yet in this event is attached to the
  chosen team; `password_setup_required` is `false` when that account already
  has a password and `true` when it is still passwordless.
- `name`: string, 2..160 characters. `team_id`: UUID; malformed, missing,
  cross-event, or **cross-tenant** -> non-enumerating `404 NOT_FOUND`
  (`require_team_in_tenant` / `_as_uuid`); the team must belong to this
  event. `event_id` (path): UUID, tenant-scoped `404`. Malformed input never
  reaches `CAST(... AS uuid)` as a 500; schema violations -> `422` /
  `VALIDATION_ERROR`.
- **Capacity, atomically.** Event row locked `FOR UPDATE`; event-level
  participant cap `event.max_participants` -> `VALIDATION_ERROR`; per-team
  cap `settings.max_team_members` -> `409 TEAM_FULL`; target team locked
  `FOR UPDATE`; duplicate/membership races -> `IntegrityError` mapped to
  `VALIDATION_ERROR`. All inserts + audit in one transaction.
- **Creates a passwordless participant.** A new account is inserted with
  `role='participant'`, `password_hash=NULL`, in the **event's** tenant. No
  invite/activation token. The walk-in participant chooses an initial
  password at first sign-in only if they already belong to a team; unknown
  emails / passwordless staff receive the same generic invalid-credentials
  response. On-the-day handoff is out of band.
- **Audit.** `participant.registered` (actor id/role, event scope, email,
  `team_id`, `password_setup_required`, `request_id`) and `team.created`
  append-only entries in `audit.entries` (same transaction). The step-up
  itself is `auth.step_up`. Nothing is UPDATEd/DELETEd on the audit chain.

### Level 1 head start (joining during Level 1)

When the **first member** of a team is registered while Level 1 is running,
the team joins with a head start. "During Level 1" is decided by the server:
the event is running, the Level 1 stage exists, its status is
`armed`/`active`/`paused`, its start time has passed (when set; a paused stage
is exempt like the participant gate), and the stage-wide effective end plus
grace has not passed (DB clock). Joining after Level 1 ends keeps the existing
behaviour: no credit, pointer at Level 1.

- **Credit = average of the other teams' Level 1 points.** Points are read
  from `app.score_ledger_entries` for the Level 1 stage (net sums per team).
  Walk-in credit entries and their reversals are excluded, so one walk-in
  never inflates the average of the next and an organizer correction of a
  walk-in credit never distorts it either. The average runs over the other teams that have any
  Level 1 ledger activity; with no such team it is `0`. A team that already
  holds Level 1 points is topped up to the average:
  `credit = max(0, average - own Level 1 points)`, so it is never pushed
  above the average and never credited negatively. Amounts are rounded
  half-up to 2 decimals. Every team gets exactly one marker entry, including
  the 0-credit case.
- **Append-only record.** The credit is a normal ledger adjustment:
  `component='adjustment'`, `kind='adjustment'`,
  `reason_code='WALKIN_L1_AVERAGE'`, the registering staff actor, and a note
  carrying the average, the number of teams counted, the team's own points
  and the credited amount. No ledger row is ever UPDATEd or DELETEd; an
  organizer correction is a reversal entry. A reversal does not re-credit:
  the marker is once per team, regardless of reversal.
- **Idempotent.** The walk-in registration route locks the target team row
  before the member insert, so two registrations cannot both write the
  marker. A retry or a second member registration finds the marker and only
  moves the new member's pointer.
- **Pointer.** Members start at Level 2 (`participant_pointers` =
  `(2, explain)`), and Level 1 progress becomes `available`. The Level 2 gate
  skips the "every teammate finished Level 1" part for a credited team.
- **Level 1 stays open while its window is open.** Until Level 1 reaches
  `submitted`, `auto_submitted` or `missed` AND while Level 1 is not closed
  (terminal stage status or effective end plus grace), the member can still
  enter the Level 1 workspace, save drafts, upload artifacts, run hidden tests
  and submit. A level that has ended is no longer revisitable. A revisit
  submit records the submission but never moves the pointer backwards. The
  deadline auto-submit still includes open revisit work at the deadline (it
  uses the pending predicate, not the entry allowance) and also never moves
  the pointer backwards.
- **Audit.** `team.walkin_level1_credit` records the average, counted teams,
  own points, credit and ledger entry id; the registration audit adds
  `walkin_start_level` when the pointer moved.

## 3. Consistency with invariants

- Server owns time/state/truth; identity from token; capacity checked under
  row locks; everything committed in one transaction (not the submission
  path, invariant 5, but the same one-transaction discipline).
- Tenant/event scoping REM-001 (`require_event_in_tenant`,
  `require_team_in_tenant`); non-enumerating 404. No cross-tenant write.
- The score ledger stays append-only: the Level 1 head-start credit is a
  recorded adjustment with a reason code and note, never an UPDATE/DELETE.
- Stable error catalog; no stack traces; no account-existence signal.
- No new database migration; no schema change. Ground truth untouched.

## 4. UI

`/walkin` on the **staff** SPA (`frontend/src/pages/admin/WalkInRegistration.tsx`),
also linked in the admin sidebar and in the reviewer console navigation
(`frontend/src/staff/chrome.tsx`). `RequireRole` allows `reviewer`, `organizer`,
`admin`. The page lists tenant events (`SelectedEventProvider` ->
`GET /v1/admin/events`), lists event teams, has a **fresh step-up** panel
(shared `StepUpPanel`, five-minute window, re-prompts on `ADMIN_STEP_UP_REQUIRED`),
and two forms: register a walk-in participant (email, name, team) and create a
walk-in team. Client-side checks (min lengths, email type, trim) are
convenience only; the server re-validates. No participant content is rendered
as HTML. No em dashes.

On the participant console the server's `revisitable` flag drives the UI: the
level list marks Level 1 with a `walk-in` chip and a Finish action, the route
guard lets the member open Level 1 while ahead, and the Level 1 explain page
shows a head-start banner. These are affordances only; every endpoint
re-checks the revisit server-side. Staff portal SPA fallback serves `/walkin`
(`deploy/nginx-staff.conf` `try_files ... /admin.html`); staff-family `/v1`
calls route to the staff API. The participant portal does not expose it.

## 5. Deployment integration

- **No new service, no new migration, no new environment variable, no new
  secret.** Walk-in registration uses the existing staff API process and the
  existing `app` tables.
- `backend/app/role_matrix.json` ships inside `backend/` in the image
  (`Dockerfile` `COPY backend /app/backend`; `ROLE_MATRIX_PATH` resolves next
  to `deps.py`). Restart processes after editing it. A missing/invalid entry
  fails boot (fail closed). The staff frontend build already includes the
  `/walkin` route; no nginx/Caddy change. In the three-service split the
  staff frontend calls only staff-API `/v1` families.
- Operators: create staff accounts (`POST /v1/auth/register`, admin +
  step-up; not part of walk-in); staff sign in on the staff origin and
  confirm identity (step-up) before registering. Verify audit chain health
  before doors (`Operations > Audit > Verify chain`).
- Runbook: `docs/EVENT_OPERATIONS_PLAYBOOK.md`. Deployment:
  `docs/DEPLOYMENT_RUNBOOK.md`. Role model: DEC-6 in
  `docs/audit/discovery/confirmed-decisions.md`; `backend/app/role_matrix.json`.

## 6. Regression coverage

- `backend/tests/test_admin_managed_accounts.py`:
  `test_walkin_registration_requires_fresh_step_up_for_every_staff_role`
  (any staff role refused without step-up `ADMIN_STEP_UP_REQUIRED`, succeeds
  with it; malformed `team_id` -> `404 NOT_FOUND`);
  `test_walkin_registration_is_tenant_scoped` (foreign event/team ids ->
  non-enumerating `404 NOT_FOUND`, no account or membership written);
  `test_admin_only_participant_registration_move_remove_and_password_reset`
  (organizer + reviewer can create team + register; move/remove/password-reset
  stay admin-only `AUTH_FORBIDDEN`).
- `backend/tests/test_admin_event_operations.py::test_non_organizers_cannot_read_or_mutate_admin_event_operations`
  (reviewer `GET /v1/admin/events` + mutations scope; participant rejected).
- `backend/tests/test_role_matrix.py` (matrix validation, fail-closed).
- `backend/tests/test_admin_managed_accounts.py::test_participant_email_registered_in_other_tenant_creates_fresh_local_account`,
  `test_unregistered_participant_cannot_be_created_without_admin`.
- `backend/tests/test_walkin_level1.py`: average credit (including ties and
  2-decimal rounding), empty average 0 marker, top-up over existing points,
  walk-in credits excluded from later averages, once-per-team idempotency,
  audit, Level 2 entry plus Level 1 revisit (workspace, draft, submit, no
  backwards pointer), deadline auto-submit of a revisit, and the
  after-Level-1-ends behaviour.
- `frontend/tests/guards.test.mjs` (revisitable level guard) and
  `frontend/tests/render/walkin_registration.test.mjs` (every staff role
  reaches `/walkin`, a participant is denied `EX-403`, the page's staff-API
  URLs and the reviewer navigation entry are pinned); `npm run build`.
