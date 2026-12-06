Status: operator guide as of 2026-12-05. Matches the current staff + participant UI and backend routes. Dev examples use localhost; deployment examples use neutral origin placeholders (see `docs/EVENT_DEPLOYMENT_LAPTOP_TUNNEL.md` for the current hosting).

# Organizer and Admin Guide (How to Run an Event)

This guide explains how to start and run a Bug Hunt CTF event as an organizer/admin, what every admin dashboard section does, how takeover/step-up controls work, and how the participant workspace behaves.

## 1. Roles and where to log in

| Role | Where | Login URL (local staff frontend) | Login URL (deployed example) |
| --- | --- | --- | --- |
| Admin | Staff console | `http://127.0.0.1:5174/admin/login` | staff deployment `/admin/login` (staff frontend) |
| Organizer | Staff console | `http://127.0.0.1:5174/admin/login` | staff deployment `/admin/login` |
| Reviewer | Review console | `http://127.0.0.1:5174/admin/login` then `/review` | staff deployment |
| Participant | Participant app | `http://127.0.0.1:5173/login` | `<participant-origin>/login` |

Notes:
- Staff and participant are separate frontend builds. Participant frontend must not expose staff routes.
- Staff session tokens are separate from participant session tokens.
- Step-up (recent password confirmation) is required for sensitive admin actions.

## 2. Before event day (checklist)

1. Deploy backend and frontend (see `docs/DEPLOY_FROM_SCRATCH_CLOUDFLARE.md`).
2. Confirm health:
   - `GET /health` on API returns 200.
   - participant app loads.
   - staff app loads.
3. Confirm secrets are real (not dev placeholders): `JWT_SECRET`, `JWT_SECRET_STAFF`, `VERIFICATION_SECRET`, DB passwords.
4. Seed/prepare event data:
   - create admin/organizer accounts (controlled process).
   - create event, stages, teams, participants.
   - lock repo choices (or let participants lock as designed).
5. Run readiness checks in Admin > Event configuration / Readiness gate.
6. Run load test for expected peak (30-40 users): see `docs/LOAD_TESTING.md`.
7. Prepare announcements and support channel.

## 3. How to start an event as organizer (step by step)

This is the practical operator flow. Use the staff console (`/admin`).

### Step 1: Sign in

1. Open staff frontend `/admin/login`.
2. Sign in with organizer/admin credentials.
3. You land in Admin control room (`/admin`).

### Step 2: Create/select the event

Go to **Live Operations** (`/admin/operations`).

- If no event exists, click **Create event**.
- Fill:
  - Name (event display name)
  - Slug (lowercase, dashes)
  - Duration (minutes)
  - Max participants
  - Max teams
- Create event.

The event record is the parent for stages, teams, participants, announcements, scoring, and readiness.

### Step 3: Configure stages and event config

Go to **Event configuration** (`/admin/event-config`).

1. **Create stages**
   - Use "Create standard level stages" to create Level 1-4 if missing.
   - Or create a stage manually (name, kind `level`/`main`, ordinal, max points, submission cap, cooldown).

2. **Event configuration revisions**
   - Edit JSON config as needed.
   - Provide a reason (minimum 5 chars).
   - Save revision.
   - If "Freeze after save" is checked, config is frozen.
   - You can load a previous revision into the editor.

3. **Create teams**
   - Enter team name and create.
   - The join code is shown once; copy it securely.

4. **Time adjustment / score adjustment**
   - Time adjustment: records a stage time adjustment (audited). Use only when needed.
   - Manual score adjustment: admin + step-up required. Enter team, points, reason, and confirm. This writes an audited adjustment.

### Step 4: Register participants and staff

Go to **Participants** (`/admin/participants`).

- **Register participant**: email, name, team. (Admin may need step-up.)
- **Register staff account**: email, name, role, initial password (admin + step-up).
- **Teams panel**: view team IDs/codes.
- **Roster**:
  - filter by team/email
  - move participant to another team
  - reset participant password (admin + step-up)
  - remove participant (admin + step-up, confirmation required)

### Step 5: Complete readiness gate

Go to **Live Operations** (`/admin/operations`) and find the **Readiness gate** panel.

- Every readiness item must be checked before going live.
- Enter a reason (3-500 chars) for readiness changes.
- Click **Check** for each item.
- If unchecked items remain, going live is blocked.

### Step 6: Go live (event lifecycle)

In **Live Operations** > Events and lifecycle:

- Select the event.
- Use lifecycle transition buttons (with reason). Typical flow:
  - `draft` -> ... -> `ready` -> `live` (exact allowed transitions depend on current status; UI shows valid actions).
- Provide a transition reason (required, 3-500 chars).

When event is live, participants can sign in and follow the level flow (subject to stage state/windows).

### Step 7: Run stages (level operations)

In **Live Operations** > Stage control:

For each stage:
- Check status (`draft`, `active`, `ended`, etc.).
- Enter reason (required for control actions).
- Actions may include (depending on status): start/activate, pause/resume, end, extend, evaluate, release.
- **Extend**: enter seconds (1-3600) and reason.
- **Evaluate**: compute/evaluate results for ended stage.
- **Release**: publish results/leaderboard when allowed. If already published but snapshot delivery needs re-arm, release action may re-arm as designed.

Important:
- Keep reasons clear; they go to audit logs.
- Release makes results visible only when backend rules are satisfied (release/publish state).

### Step 8: Communicate

In **Live Operations** > Announcement composer:

- Pick severity.
- Pick audience.
- Write body (3-1000 chars).
- Publish announcement.

Participants see announcements in their app (and event announcement endpoints).

### Step 9: Monitor

Use:
- **Overview**: status, recent staff activity, quick actions.
- **Evaluations**: queue/submission evaluation state.
- **Scoreboard**: standings.
- **Malpractice**: flags/review.
- **Infrastructure**: health/runtime info.
- **Notification Centre**: notifications.

### Step 10: Close/end

- End active stages when time is over.
- Evaluate and release results.
- Move event to closed/finalized as appropriate.
- Export/record final scoreboard and audit evidence as required by ops.

## 4. Admin dashboard: every section explained

The staff console route is `/admin` with a left navigation shell.

### Overview (`/admin`)

Purpose: control-room summary.

What you see:
- Event status (current event, status chip, config/rules version, readiness summary).
- Recent staff activity (audit trail entries: action, actor, target, time).
- Quick actions: links to Event configuration, Participants, Notifications.
- Server status: API/DB/runner quick status.

Use it to confirm you are on the right event and see recent admin actions.

### Participants (`/admin/participants`)

Purpose: manage people and team membership.

Features:
- **Register staff account** (admin, step-up): create organizer/admin/reviewer accounts.
- **Register participant**: create participant account and assign team.
- **Teams**: view teams and join codes/IDs.
- **Registered participant roster**: search/filter, move participant between teams, reset password, remove participant.
- Safety controls: step-up required for sensitive actions; confirmation for destructive actions.

### Evaluations (`/admin/evaluations`)

Purpose: inspect evaluation/submission processing.

Features (typical):
- view evaluation queue/items
- inspect submission evaluation status
- track failures/retries

Use during event to confirm submissions are being evaluated.

### Scoreboard (`/admin/scoreboard`)

Purpose: view ranking/scores.

Features:
- event/stage scoreboard view
- team scores and ranking
- use after evaluation/release to verify standings

### Malpractice (`/admin/malpractice`)

Purpose: review malpractice signals/flags.

Features:
- view flagged behavior/incidents
- inspect evidence/details
- take moderation/review actions as available

Use for integrity monitoring; follow event rules and audit requirements.

### Infrastructure (`/admin/infrastructure`)

Purpose: runtime/infrastructure status.

Features:
- service health indicators
- environment/runtime checks
- operational signals for debugging outages

### Event configuration (`/admin/event-config`)

Purpose: configure event structure.

Features:
- **Create standard level stages** (Level 1-4).
- **Create stage** manually.
- **Event config revisions**: JSON editor, reason, save, freeze, load previous revision.
- **Create team**: creates team and shows join code.
- **Time adjustment**: apply audited stage time delta.
- **Manual score adjustment** (admin + step-up): add/subtract points with reason and confirmation.

### Admin accounts (`/admin/admins`)

Purpose: admin account/role management.

Features:
- view/manage staff admin accounts (subject to permissions)
- role-sensitive actions require admin + step-up

### Notification Centre (`/admin/notifications`)

Purpose: manage/view notifications.

Features:
- review notifications/events
- operational messaging visibility

### Live Operations (`/admin/operations`)

Purpose: real-time event control.

Features:
- **Events and lifecycle**: create event, transition event status.
- **Readiness gate**: checklist that must be complete before go-live.
- **Stage control**: start/pause/resume/end/extend/evaluate/release.
- **Announcement composer**: publish announcements to selected audience.

This is the main page used during event start and live control.

### Challenges (`/admin/challenges`)

Purpose: challenge authoring/management tools.

Features:
- challenge/challenge-version related management
- tabs for challenge tooling (depends on configured challenge)

### Ground-truth bugs / flags (`/admin/ground-truth-bugs`, `/admin/ground-truth-flags`)

Purpose: restricted staff-only ground truth authoring.

Features:
- manage answer-key bug/flag records (staff only)
- step-up and sealed-version rules apply
- never exposed in participant build

These are sensitive; do not leak to participants.

## 5. Takeover, step-up, and sensitive-action controls

The term "takeover" can mean different things; this platform uses explicit controls.

### A. Step-up (admin re-authentication window)

Sensitive admin actions require a recent password confirmation ("step-up").

How it works:
- UI shows a Step-up panel / "Step-up required" hint.
- Admin confirms password.
- A short elevated window is enabled.
- Sensitive actions (staff account creation, password resets/removals, manual score adjustments, some lifecycle/stage controls) require this elevated state.

If step-up expires, repeat confirmation.

### B. Reason-gated actions

Many admin actions require a reason (for audit trail), for example:
- lifecycle transitions
- readiness changes
- stage control actions
- manual score adjustments
- config revisions

Always write a real reason. These are audit evidence.

### C. Review claim takeover (reviewer workflow)

In the review queue, a reviewer can claim an item. If another reviewer already claimed it:
- fresh claim: conflict (cannot silently take over)
- stale claim (older than the takeover threshold): takeover is allowed by backend rules

This prevents two reviewers from editing the same fresh claim, but allows recovery from abandoned/stale claims.

### D. Operational takeover (human handover)

When one organizer/admin takes over from another during an event:
1. Confirm who has admin access and step-up capability.
2. Open Overview and Live Operations.
3. Check event status, active stage, readiness, recent audit activity.
4. Check announcements and incident state.
5. Do not run destructive scripts (`--release`, DB reset) without explicit confirmation.
6. Record takeover in ops channel/log with timestamp and reason.

## 6. Participant workspace: everything explained

Participant route: `/level/{n}/run` (workspace). It is gated by server state.

### Entry and gating

The workspace loads from backend (`GET /v1/levels/{n}/workspace`). Access requires:
- authenticated participant
- rules accepted
- participant is in the correct event/team context
- level gate satisfied (previous level/state rules)
- level/stage is open in the active window (as enforced by backend)
- repo locked when required

If blocked, the UI shows the error (for example level not open / gate not satisfied).

### Top bar

Shows:
- event name
- `Level N workspace` and level title
- status chips (editable/read-only, points)
- timer (time left)
- connection state (online/offline)
- team name
- buttons: Explain, Rules, Guide, Report a problem, Submit level
- for read-only levels: Flag panel toggle

### Main layout

The workspace is a multi-panel interface:

1. **Repository files (left)**
   - file tree/list for the challenge repo.
   - click file to open.
   - read-only levels: browse source for bug reports.
   - editable levels (3-4): browse and edit files.

2. **Code viewer/editor (center)**
   - tabs for opened files.
   - open/close tabs.
   - read-only mode for levels 1-2.
   - editable mode for levels 3-4.
   - line selection (used for flag evidence in levels 1-2).
   - shows active file path and language.

3. **Right/bottom panels (depends on level)**
   - **Level 1-2 (read-only): Flag panel**
     - create bug reports/flags from selected evidence.
     - choose line range/file, category, description/title as required.
     - save/update/delete drafts locally and sync with draft state.
   - **Level 3-4 (editable): Build panel**
     - run build/test/check actions (only where enabled).
     - view build status/logs/results.
     - upload artifact (if used).
     - submit mode can be computed diff or artifact depending on flow.

### Drafts and autosave

The workspace keeps local draft state (flags for L1/L2, edited files for L3/L4, tabs/selection).

Behavior:
- autosave indicator shows status (saved/saving/queued/conflict/error as applicable).
- if offline, drafts queue locally.
- when back online, queued state can be retried.
- conflict handling: user may choose "Use this browser's draft" or "Use the server draft".

### Submission outbox

If a submission is queued (offline or retry needed):
- outbox panel shows queued submissions.
- **Retry now** sends queued submissions.
- discard option removes a queued entry (only when intended).

### Submit flow

- **Level 1-2**: submit flags/report set for the level.
  - if no flags, UI asks for confirmation (empty submission).
  - submits through level submit endpoint.
- **Level 3-4**: submit patch/artifact according to level mode.
  - may compute diff from edited files.
  - artifact upload path can be used when available.
  - submission can be queued if offline.

On success:
- submission is recorded.
- UI navigates/updates to submissions or next state as designed.

On failure:
- inline error shown.
- if offline/transport issue, submission may be queued.

### Workspace tabs/pages around workspace

Participants also use:
- `/dashboard`: level cards, progress, points, team, leaderboard preview/resume.
- `/level/{n}/explain`: level brief/context.
- `/level/{n}/rules`: level rules.
- `/level/{n}/guide`: how to solve/submit.
- `/level/{n}/repo/{optionKey}`: repo details (when applicable).
- `/app/submissions`: submission history.
- `/app/submissions/{id}`: submission detail.
- `/app/results`: results (when released).
- `/app/leaderboard`: leaderboard (when released/visible).
- `/app/account`: account/profile.

### What to do if workspace does not open

Check in this order:
1. Is the user logged in as participant?
2. Has the participant accepted rules?
3. Is event live and target level active/open?
4. Is repo locked for the team?
5. Is the participant pointer/gate at the right level?
6. Is backend healthy (`/health`)?

Dev shortcut (not for real live event unless intended):

```bash
docker exec -i bug-hunt-hackathon-staff-api-1 python - --level 3 < scripts/checkout_level_workspace.py
```

This sets DB state so `/level/3/run` can open for dev participants.

## 7. Dev helper scripts (ops/dev only)

| Script | Purpose |
| --- | --- |
| `scripts/seed_dev_work_data.py` | Idempotent dev data seeder (repo lock, flow state, window/pointer repair, sample submissions/scores/snapshot). `--release` is opt-in and disruptive for live level state. |
| `scripts/checkout_level_workspace.py` | Move participants to a level and open workspace directly (`--level 2|3|4`, `--node exec|explain`, `--email`, `--dry-run`). Dev-only. |
| `scripts/checkout_level2_workspace.py` | Wrapper for level 2. |
| `scripts/checkout_level3_workspace.py` | Wrapper for level 3. |
| `scripts/checkout_level4_workspace.py` | Wrapper for level 4. |
| `scripts/load_test.py` | Original load test. |
| `scripts/load_test_peak.py` | Peak 30-40 user load test. |

## 8. Safety notes

- Do not expose `organizer/` restricted materials, flags, or answer keys.
- Do not run destructive DB resets on a live event.
- Do not use `--release` or stage-activation scripts on a real live event unless that is the intended operator action.
- Keep audit reasons meaningful.
- Rotate dev credentials/secrets before any public event.
