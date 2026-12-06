"""Four-level flow domain: node state machine, monotonic pointer, gates.

The server owns progression (baseline section 4). This module is the single
place where legal node transitions are defined; routers call the helpers
inside their transactions so illegal state changes are rejected atomically.
Pure functions live next to the DB helpers and carry no I/O, so the state
machine is unit-testable without a database.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from . import level_settings, walkin
from .errors import ApiError

LEVEL_COUNT = 4
# node ordering index: explain < exec < done
NODE_ORDER = {"explain": 0, "exec": 1, "done": 2}
# MANUAL-REVALIDATION (REM-062): terminal-state semantics (RELEASED→FINAL,
# DISPUTED→RESOLVED) must be reconciled with the DB transition constraints.
LEVEL_STATUSES = ("locked", "available", "in_progress", "submitted", "auto_submitted", "missed")
DONE_STATUSES = ("submitted", "auto_submitted")

# Explanation period: each level opens its explanation page this many minutes
# before its execution window starts (owner intent: participants get a
# guaranteed reading period between rounds). Configurable per level through
# the stage config key ``explain_minutes``; the value is clamped so a typo can
# never open an explanation days early.
DEFAULT_EXPLAIN_MINUTES = 15
MAX_EXPLAIN_MINUTES = 240
# Terminal stage statuses: a level in one of these is closed for good.
CLOSED_STAGE_STATUSES = ("ended", "evaluating", "released", "final")


class FlowError(ApiError):
    """Raised for illegal progression attempts; uses the shared error envelope."""


def node_key(level_no: int, node: str) -> tuple[int, int]:
    return (int(level_no), NODE_ORDER[node])


def assert_forward(current: tuple[int, str], new: tuple[int, str]) -> None:
    """Monotonic pointer rule: a transition may never move backwards (spec 4.5)."""
    if node_key(*new) < node_key(*current):
        raise FlowError(
            "LEVEL_ALREADY_SUBMITTED",
            message="This level is already submitted and cannot be reopened.",
        )


def next_position(level_no: int, node: str, last_level: int = LEVEL_COUNT) -> tuple[int, str] | None:
    """The position that follows (level_no, node); None when the flow is done.

    ``last_level`` is the last level the event actually runs (per-event level
    enablement, see level_settings). Submitting it lands the pointer on that
    level's terminal ``done`` node instead of a level the event does not run.
    """
    if node == "explain":
        return (int(level_no), "exec")
    if node == "exec":
        if int(level_no) >= int(last_level):
            return (int(level_no), "done")
        return (int(level_no) + 1, "explain")
    return None


def event_config(session: Session, event_id: str) -> dict:
    """The event's configuration JSON (empty object when the event has none)."""
    row = session.execute(
        text("SELECT config FROM app.events WHERE id = CAST(:e AS uuid)"),
        {"e": str(event_id)},
    ).first()
    return dict(row[0] or {}) if row else {}


# --- DB helpers (call inside an app_session transaction) ----------------------


def get_pointer(session: Session, event_id: str, user_id: str) -> dict | None:
    row = (
        session.execute(
            text(
                "SELECT user_id, event_id, level_no, node, updated_at FROM app.participant_pointers "
                "WHERE user_id = CAST(:u AS uuid) AND event_id = CAST(:e AS uuid)"
            ),
            {"u": user_id, "e": event_id},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def get_pointer_for_update(session: Session, event_id: str, user_id: str) -> dict | None:
    # Confirmed (REM-057): SELECT ... FOR UPDATE locks the pointer row so the
    # monotonicity check + update serialize against concurrent advances. The
    # lock predicate includes event_id, so only this event's pointer row locks.
    row = (
        session.execute(
            text(
                "SELECT user_id, event_id, level_no, node, updated_at FROM app.participant_pointers "
                "WHERE user_id = CAST(:u AS uuid) AND event_id = CAST(:e AS uuid) FOR UPDATE"
            ),
            {"u": user_id, "e": event_id},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def _require_event(session: Session, event_id: str) -> None:
    """Fail closed with a non-enumerating NOT_FOUND when the event is missing.

    Called before any pointer/progress insert so a missing event surfaces as a
    deliberate 4xx (FlowError NOT_FOUND) instead of a foreign-key IntegrityError
    / 500. The message never reveals whether the event, the user or the pointer
    row is the missing piece.
    """
    row = session.execute(
        text("SELECT 1 FROM app.events WHERE id = CAST(:e AS uuid)"),
        {"e": str(event_id)},
    ).first()
    if row is None:
        raise FlowError("NOT_FOUND", message="Event not found.")


def init_participant_flow(session: Session, event_id: str, user_id: str) -> dict:
    """Create pointer + progress rows on first touch: start at L1 explain.

    Level 1 stays `locked` until the team lead locks the repo; L2+ start
    `locked` behind the team gate. Idempotent, keyed to the trusted
    (event_id, user_id) pair. The check-then-insert pattern is safe under
    concurrency because every INSERT carries ON CONFLICT DO NOTHING (the
    dashboard fires several init-touching requests on mount, and two of them
    racing must not 500 on the unique constraints). If the post-insert re-read
    still finds no pointer for this event, a FlowError 4xx is raised (never an
    assert/500): under the pre-0025 user-global unique keys that is the
    documented deterministic outcome for a multi-membership user whose rows
    live in another event (DB-4 / PLAN §6 mode 1), not an abnormal crash.
    """
    _require_event(session, event_id)
    ptr = get_pointer(session, event_id, user_id)
    if ptr is not None:
        return ptr
    session.execute(
        text(
            "INSERT INTO app.participant_pointers (id, user_id, event_id, level_no, node) "
            "VALUES (CAST(:id AS uuid), CAST(:u AS uuid), CAST(:e AS uuid), 1, 'explain') "
            "ON CONFLICT DO NOTHING"
        ),
        {"id": __import__("uuid").uuid4().__str__(), "u": user_id, "e": event_id},
    )
    session.execute(
        text(
            "INSERT INTO app.participant_progress (id, user_id, event_id, level_no, status) "
            "VALUES (CAST(:id AS uuid), CAST(:u AS uuid), CAST(:e AS uuid), 1, 'locked') "
            "ON CONFLICT DO NOTHING"
        ),
        {"id": __import__("uuid").uuid4().__str__(), "u": user_id, "e": event_id},
    )
    for n in range(2, LEVEL_COUNT + 1):
        session.execute(
            text(
                "INSERT INTO app.participant_progress (id, user_id, event_id, level_no, status) "
                "VALUES (CAST(:id AS uuid), CAST(:u AS uuid), CAST(:e AS uuid), :n, 'locked') "
                "ON CONFLICT DO NOTHING"
            ),
            {"id": __import__("uuid").uuid4().__str__(), "u": user_id, "e": event_id, "n": n},
        )
    ptr = get_pointer(session, event_id, user_id)
    if ptr is None:
        # DB-4 transitional (PLAN §6 mode 1): under the pre-0025 user-global
        # keys the INSERTs above are conflict-swallowed when this user's rows
        # exist only in another event, so the re-read stays empty. Surface a
        # deliberate 4xx instead of an assert-driven 500.
        raise FlowError("NOT_FOUND", message="Participant flow state could not be initialized for this event.")
    return ptr


def advance_pointer(session: Session, event_id: str, user_id: str, new_level: int, new_node: str) -> dict:
    """Move the pointer forward only. Locks the row, validates monotonicity."""
    ptr = get_pointer_for_update(session, event_id, user_id)
    if ptr is None:
        raise FlowError("NOT_FOUND", message="No progress record for this participant.")
    assert_forward((int(ptr["level_no"]), str(ptr["node"])), (int(new_level), str(new_node)))
    session.execute(
        text(
            "UPDATE app.participant_pointers SET level_no = :l, node = :n, updated_at = now() "
            "WHERE event_id = CAST(:e AS uuid) AND user_id = CAST(:u AS uuid)"
        ),
        {"l": int(new_level), "n": new_node, "e": event_id, "u": user_id},
    )
    return {"level_no": int(new_level), "node": new_node}


def set_level_status(
    session: Session,
    event_id: str,
    user_id: str,
    level_no: int,
    status: str,
    *,
    submission_id: str | None = None,
    submitted_at=None,
) -> None:
    if status not in LEVEL_STATUSES:
        raise FlowError("VALIDATION_ERROR", details={"status": "Unknown level status."})
    updated = session.execute(
        text(
            "UPDATE app.participant_progress SET status = :s, "
            "submission_id = COALESCE(CAST(:sid AS uuid), submission_id), "
            "submitted_at = COALESCE(:at, submitted_at), updated_at = now() "
            "WHERE user_id = CAST(:u AS uuid) AND level_no = :l AND event_id = CAST(:e AS uuid)"
        ),
        {"s": status, "sid": submission_id, "at": submitted_at, "u": user_id, "l": int(level_no), "e": event_id},
    )
    if updated.rowcount == 0:
        # the row should exist from init; create defensively so an organizer
        # change never dead-ends a participant. The event comes from the trusted
        # caller parameter, never a pointer subquery. A missing event is a
        # non-enumerating NOT_FOUND (never an FK IntegrityError / 500); the bare
        # ON CONFLICT DO NOTHING keeps the insert schema-agnostic (DB-4 / PLAN
        # §6 strategy item 2): swallowed under the pre-0025 user-global keys,
        # precise under the event-scoped keys.
        _require_event(session, event_id)
        session.execute(
            text(
                "INSERT INTO app.participant_progress (id, user_id, event_id, level_no, status, submission_id, submitted_at) "
                "SELECT CAST(:id AS uuid), CAST(:u AS uuid), CAST(:e AS uuid), :l, :s, CAST(:sid AS uuid), :at "
                "ON CONFLICT DO NOTHING"
            ),
            {
                "id": __import__("uuid").uuid4().__str__(),
                "u": user_id,
                "e": event_id,
                "l": int(level_no),
                "s": status,
                "sid": submission_id,
                "at": submitted_at,
            },
        )
        # DB-4 transitional (PLAN §6 mode 2): two swallow shapes exist under the
        # old user-global keys — the row pre-exists in THIS event (re-UPDATE
        # lands the status) or the row exists only in ANOTHER event (the
        # insert is swallowed on the old user key and the re-UPDATE matches 0
        # rows: the status write silently no-ops in that shape, never a
        # cross-event write; the callers' pointer gates surface the 4xx).
        # Under the event-scoped keys (0025) the insert simply succeeds and
        # the re-UPDATE is a no-op.
        session.execute(
            text(
                "UPDATE app.participant_progress SET status = :s, "
                "submission_id = COALESCE(CAST(:sid AS uuid), submission_id), "
                "submitted_at = COALESCE(:at, submitted_at), updated_at = now() "
                "WHERE user_id = CAST(:u AS uuid) AND level_no = :l AND event_id = CAST(:e AS uuid)"
            ),
            {"s": status, "sid": submission_id, "at": submitted_at, "u": user_id, "l": int(level_no), "e": event_id},
        )


def get_level_status(session: Session, event_id: str, user_id: str, level_no: int) -> str | None:
    row = session.execute(
        text(
            "SELECT status FROM app.participant_progress "
            "WHERE user_id = CAST(:u AS uuid) AND level_no = :l AND event_id = CAST(:e AS uuid)"
        ),
        {"u": user_id, "l": int(level_no), "e": event_id},
    ).first()
    return str(row[0]) if row else None


def get_all_progress(session: Session, event_id: str, user_id: str) -> list[dict]:
    rows = (
        session.execute(
            text(
                "SELECT level_no, status, submission_id, submitted_at FROM app.participant_progress "
                "WHERE user_id = CAST(:u AS uuid) AND event_id = CAST(:e AS uuid) ORDER BY level_no"
            ),
            {"u": user_id, "e": event_id},
        )
        .mappings()
        .all()
    )
    return [dict(r) for r in rows]


# --- gates --------------------------------------------------------------------


def level_stage(session: Session, event_id: str, level_no: int) -> dict | None:
    """The level's stage row (kind='level', ordinal = level_no)."""
    row = (
        session.execute(
            text(
                "SELECT id, name, kind, ordinal, status, starts_at, ends_at, ended_at, grace_seconds, config "
                "FROM app.stages WHERE event_id = CAST(:e AS uuid) AND kind = 'level' AND ordinal = :n"
            ),
            {"e": event_id, "n": int(level_no)},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def _effective_end(session: Session, stage: dict, user_id: str):
    base = stage.get("ends_at")
    if base is None:
        return None
    adj = session.execute(
        text(
            "SELECT COALESCE(SUM(delta_seconds), 0) FROM app.time_adjustments "
            "WHERE stage_id = CAST(:s AS uuid) AND (user_id IS NULL OR user_id = CAST(:u AS uuid))"
        ),
        {"s": str(stage["id"]), "u": user_id},
    ).scalar_one()
    return base + timedelta(seconds=int(adj or 0))


def explain_minutes(stage: dict) -> int:
    """The level's explanation lead time in minutes (stage config, default 15)."""
    raw = (stage.get("config") or {}).get("explain_minutes", DEFAULT_EXPLAIN_MINUTES)
    try:
        minutes = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_EXPLAIN_MINUTES
    return max(0, min(minutes, MAX_EXPLAIN_MINUTES))


def explanation_opens_at(stage: dict):
    """When the explanation page's guaranteed period starts (starts_at minus lead)."""
    starts_at = stage.get("starts_at")
    if starts_at is None:
        return None
    return starts_at - timedelta(minutes=explain_minutes(stage))


def _window_closed(stage: dict, eff_end, now) -> bool:
    if stage.get("status") in CLOSED_STAGE_STATUSES:
        return True
    if stage.get("status") == "paused":
        # A paused level's clock is stopped: the deadline has not passed.
        return False
    if eff_end is None:
        return False
    return now > eff_end + timedelta(seconds=int(stage.get("grace_seconds") or 0))


def level_closed(session: Session, stage: dict, user_id: str, now) -> bool:
    """Whether this level is over for good (terminal status or window + grace).

    The server clock and the participant's effective end decide. A paused
    level is not closed: its clock is stopped until the organizers resume it.
    """
    return _window_closed(stage, _effective_end(session, stage, user_id), now)


def _accepting_work(stage: dict, closed: bool, now) -> bool:
    if closed:
        return False
    if stage.get("status") not in ("armed", "active"):
        return False
    starts_at = stage.get("starts_at")
    return starts_at is None or now >= starts_at


def level_accepting_work(session: Session, stage: dict, user_id: str, now) -> bool:
    """Whether the level can accept work right now (open window, started).

    Reading the explanation is intentionally wider than this: only the
    execution workspace, drafts, uploads and submissions need the window.
    """
    return _accepting_work(stage, level_closed(session, stage, user_id, now), now)


def level_window(session: Session, stage: dict, user_id: str, now) -> dict:
    """Server-owned window facts for one level (explanation + execution).

    ``starts_at`` is the execution start; the explanation period is the
    ``explain_minutes`` before it. ``closed`` is the lockout flag: a closed
    level cannot be re-entered. No client input participates.
    """
    eff_end = _effective_end(session, stage, user_id)
    closed = _window_closed(stage, eff_end, now)
    return {
        "explain_minutes": explain_minutes(stage),
        "explanation_opens_at": explanation_opens_at(stage),
        "ends_at_effective": eff_end,
        "closed": closed,
        "accepting_work": _accepting_work(stage, closed, now),
    }


def compute_gate(
    session: Session,
    event_id: str,
    user_id: str,
    team_id: str | None,
    level_no: int,
    now,
    event_config_json: dict | None = None,
) -> dict:
    """Authoritative gate decision for entering level `level_no` (spec 4.3).

    Returns {allowed, reason, waiting_on, stage_status}. Never cached; callers
    use it at request time inside their own transaction. The team gate reads
    this event's progress only (event_id scopes every progress join).

    Per-event level enablement (level_settings): a level the event does not run
    is refused before any schedule or team check, with a stable reason the
    frontend hides entirely. Levels 3 and 4 default off.
    """
    cfg = event_config_json if event_config_json is not None else event_config(session, event_id)
    if not level_settings.level_enabled(cfg, level_no):
        return {
            "allowed": False,
            "reason": "This level is not part of this event.",
            "waiting_on": [],
            "stage_status": None,
            "disabled": True,
        }
    # MANUAL-REVALIDATION (REM-062): window cutoffs use the caller's clock here;
    # leaderboard/release cutoffs must use DB time.
    stage = level_stage(session, event_id, level_no)
    if stage is None:
        return {"allowed": False, "reason": "Level not configured yet.", "waiting_on": [], "stage_status": None}

    # 1. schedule: the level window must be open for entry
    if stage["status"] == "paused":
        return {
            "allowed": False,
            "reason": "The level is paused. Your timer is stopped.",
            "waiting_on": [],
            "stage_status": stage["status"],
        }
    if stage["status"] not in ("armed", "active"):
        return {
            "allowed": False,
            "reason": "The level is not open yet."
            if stage["status"] in ("draft", "sealed")
            else "The level window has closed.",
            "waiting_on": [],
            "stage_status": stage["status"],
        }
    if stage["status"] == "armed" and stage["starts_at"] is not None and now < stage["starts_at"]:
        return {
            "allowed": False,
            "reason": f"The level opens at {stage['starts_at'].isoformat()}.",
            "waiting_on": [],
            "stage_status": stage["status"],
        }
    eff_end = _effective_end(session, stage, user_id)
    grace = int(stage["grace_seconds"] or 0)
    if eff_end is not None and now > eff_end + timedelta(seconds=grace):
        return {
            "allowed": False,
            "reason": "The level window has closed.",
            "waiting_on": [],
            "stage_status": stage["status"],
        }

    # 2. level 1 requires the team repo lock
    if level_no == 1:
        if team_id is None:
            return {
                "allowed": False,
                "reason": "You are not assigned to a team yet.",
                "waiting_on": [],
                "stage_status": stage["status"],
            }
        choice = session.execute(
            text("SELECT option_key FROM app.team_repo_choices WHERE team_id = CAST(:t AS uuid)"),
            {"t": str(team_id)},
        ).first()
        if choice is None:
            return {
                "allowed": False,
                "reason": "Waiting for your team lead to lock the repository.",
                "waiting_on": [],
                "stage_status": stage["status"],
            }
        return {"allowed": True, "reason": "ok", "waiting_on": [], "stage_status": stage["status"]}

    # 3. levels 2+: the team gate - every teammate done with the previous level
    if team_id is None:
        return {
            "allowed": False,
            "reason": "You are not assigned to a team yet.",
            "waiting_on": [],
            "stage_status": stage["status"],
        }
    # Walk-in head start: a team credited at the desk during Level 1 starts at
    # Level 2, so the Level 1 completion gate does not apply to it. Level 1
    # itself stays reachable through the revisit allowance below.
    if level_no == 2 and walkin.credit_exists(session, event_id, str(team_id)):
        return {"allowed": True, "reason": "ok", "waiting_on": [], "stage_status": stage["status"]}
    waiting = (
        session.execute(
            text(
                "SELECT u.name, u.email, COALESCE(pp.status, 'locked') AS status "
                "FROM app.team_members tm JOIN app.users u ON u.id = tm.user_id "
                "LEFT JOIN app.participant_progress pp ON pp.user_id = tm.user_id AND pp.level_no = :prev "
                "AND pp.event_id = CAST(:e AS uuid) "
                "WHERE tm.team_id = CAST(:t AS uuid) "
                "AND (pp.status IS NULL OR pp.status NOT IN ('submitted', 'auto_submitted'))"
            ),
            {"t": str(team_id), "prev": int(level_no) - 1, "e": event_id},
        )
        .mappings()
        .all()
    )
    if waiting:
        return {
            "allowed": False,
            "reason": f"Waiting for {len(waiting)} teammate(s) to finish level {level_no - 1}.",
            "waiting_on": [{"name": w["name"], "status": w["status"]} for w in waiting],
            "stage_status": stage["status"],
        }
    return {"allowed": True, "reason": "ok", "waiting_on": [], "stage_status": stage["status"]}


def require_gate(session: Session, event_id: str, user_id: str, team_id: str | None, level_no: int, now) -> dict:
    gate = compute_gate(session, event_id, user_id, team_id, level_no, now)
    if not gate["allowed"]:
        if gate.get("disabled"):
            raise FlowError("LEVEL_DISABLED", message=gate["reason"])
        code = (
            "REPO_NOT_LOCKED"
            if "repo" in gate["reason"].lower() or "team lead" in gate["reason"].lower()
            else ("TEAM_GATE_BLOCKED" if gate["waiting_on"] else "LEVEL_NOT_OPEN")
        )
        raise FlowError(code, message=gate["reason"], details={"waiting_on": gate["waiting_on"]})
    return gate


def teammate_view(session: Session, event_id: str, team_id: str) -> list[dict]:
    """Team roster with per-level statuses for dashboard/gate displays.

    Scoped to the given event: every progress and pointer join is event-keyed
    so a multi-membership teammate's other-event rows never leak into the view.
    """
    rows = (
        session.execute(
            text(
                "SELECT u.id, u.name, u.email, "
                "COALESCE(pp_level1.status, 'locked') AS l1, COALESCE(pp_level2.status, 'locked') AS l2, "
                "COALESCE(pp_level3.status, 'locked') AS l3, COALESCE(pp_level4.status, 'locked') AS l4, "
                "ptr.level_no AS pointer_level, ptr.node AS pointer_node "
                "FROM app.team_members tm "
                "JOIN app.users u ON u.id = tm.user_id "
                "LEFT JOIN app.participant_progress pp_level1 ON pp_level1.user_id = tm.user_id AND pp_level1.level_no = 1 "
                "AND pp_level1.event_id = CAST(:e AS uuid) "
                "LEFT JOIN app.participant_progress pp_level2 ON pp_level2.user_id = tm.user_id AND pp_level2.level_no = 2 "
                "AND pp_level2.event_id = CAST(:e AS uuid) "
                "LEFT JOIN app.participant_progress pp_level3 ON pp_level3.user_id = tm.user_id AND pp_level3.level_no = 3 "
                "AND pp_level3.event_id = CAST(:e AS uuid) "
                "LEFT JOIN app.participant_progress pp_level4 ON pp_level4.user_id = tm.user_id AND pp_level4.level_no = 4 "
                "AND pp_level4.event_id = CAST(:e AS uuid) "
                "LEFT JOIN app.participant_pointers ptr ON ptr.user_id = tm.user_id "
                "AND ptr.event_id = CAST(:e AS uuid) "
                "WHERE tm.team_id = CAST(:t AS uuid) ORDER BY u.name"
            ),
            {"t": str(team_id), "e": event_id},
        )
        .mappings()
        .all()
    )
    return [dict(r) for r in rows]


# --- walk-in Level 1 head start (DEC-6) ---------------------------------------
#
# A team credited at the walk-in desk during Level 1 starts its members at
# Level 2. Level 1 stays reachable until the member finishes it OR Level 1
# closes: the pointer is never moved backwards, the earlier level is simply
# allowed as a revisit while its window is open, and its submit does not
# advance the pointer. Once Level 1 has ended it is no longer revisitable.

# Level 1 statuses that still accept work. 'missed' is excluded on purpose:
# the missed-level recovery flow owns that state.
LEVEL1_REVISIT_STATUSES = ("locked", "available", "in_progress")


def move_walkin_member_to_level2(session: Session, event_id: str, user_id: str) -> bool:
    """Start a walk-in member at Level 2 without closing Level 1.

    Forward-only: a pointer already at Level 2 or later is left untouched.
    Level 1 progress becomes 'available' (from 'locked') so the member can
    still view and submit Level 1 work. Returns whether anything changed.
    """
    ptr = get_pointer_for_update(session, event_id, user_id)
    if ptr is None:
        return False
    changed = False
    if int(ptr["level_no"]) < 2:
        advance_pointer(session, event_id, user_id, 2, "explain")
        changed = True
    if get_level_status(session, event_id, user_id, 1) == "locked":
        set_level_status(session, event_id, user_id, 1, "available")
        changed = True
    return changed


def level1_revisit_pending(session: Session, event_id: str, user_id: str, team_id: str | None, level_no: int) -> bool:
    """Whether this member still has open Level 1 work behind the pointer.

    This is the deadline-promise predicate used by auto-submit: it must stay
    true after the Level 1 window closes, because that is exactly when the
    scan finishes the revisit. It says nothing about whether the participant
    may still ENTER Level 1 (that is level1_revisit_allowed).
    """
    if int(level_no) != 1 or team_id is None:
        return False
    ptr = get_pointer(session, event_id, user_id)
    if ptr is None or int(ptr["level_no"]) <= 1:
        return False
    if get_level_status(session, event_id, user_id, 1) not in LEVEL1_REVISIT_STATUSES:
        return False
    return walkin.credit_exists(session, event_id, str(team_id))


def level1_revisit_allowed(
    session: Session, event_id: str, user_id: str, team_id: str | None, level_no: int, now=None
) -> bool:
    """Whether this member may still work on Level 1 while ahead of it.

    Only a walk-in-credited team qualifies, only for Level 1, only while the
    member is ahead of it, only until Level 1 reaches a done status, and only
    while Level 1 is not closed: a level that has ended is no longer
    revisitable (the lockout rule). The auto-submit scan uses
    level1_revisit_pending instead so the deadline promise survives closure.
    """
    if not level1_revisit_pending(session, event_id, user_id, team_id, level_no):
        return False
    stage = level_stage(session, event_id, 1)
    if stage is None:
        return False
    if now is None:
        now = session.execute(text("SELECT clock_timestamp()")).scalar_one()
    return not level_closed(session, stage, user_id, now)


def is_team_lead(session: Session, team_id: str, user_id: str) -> bool:
    """The explicit is_lead flag decides. Teams created before the flag
    existed fall back to the deterministic lowest joined_at member."""
    row = session.execute(
        text("SELECT user_id FROM app.team_members WHERE team_id = CAST(:t AS uuid) AND is_lead LIMIT 1"),
        {"t": str(team_id)},
    ).first()
    if row is None:
        row = session.execute(
            text(
                "SELECT tm.user_id FROM app.team_members tm WHERE tm.team_id = CAST(:t AS uuid) "
                "ORDER BY tm.joined_at ASC, tm.id ASC LIMIT 1"
            ),
            {"t": str(team_id)},
        ).first()
    return bool(row) and str(row[0]) == str(user_id)
