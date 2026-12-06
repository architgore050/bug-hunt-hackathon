"""Per-level copy/paste opt-in with a runtime-configurable penalty.

Product rule (Fall Back): there is no platform-provided coding agent.
Copy and paste are blocked by default in every level workspace. On an
attempted copy or paste the participant is shown a modal with exactly two
choices:

* accept the penalty -> copy/paste is enabled for THIS level only, and the
  penalty percent is applied to that level's score; or
* decline -> keep working with copy/paste blocked.

The opt-in never carries over: the next level starts blocked again, because
the record is keyed per (stage, team).

Penalty percent is a SINGLE SOURCE OF TRUTH stored in the database
(app.copy_paste_settings, one singleton row, ``penalty_percent``), read at
scoring time and served to participants; it is NOT hardcoded. An organizer
changes it at runtime via the admin endpoint; the seeded default is 25
(migration 0037, ``DEFAULT_PENALTY_PERCENT`` mirrors it as a fallback only).

The server owns all truth: the opt-in record, the penalty percent and the
score adjustment are decided server-side; the client can only request an
opt-in, never assert it. The in-browser blocking remains a deterrent, not a
security boundary (see CLIPBOARD_DISCLOSURE); scoring applies the penalty
for a recorded opt-in regardless of what the client did locally.

Penalty application preserves the append-only ledger invariant
(AGENTS.md invariant 3): no award is rewritten. The penalty reduces a
team's score on that level transparently by scaling each appended
kind='award' entry for the opted-in (stage, team) by ``1 - penalty/100``;
reversals and penalties are appended against the recorded (already scaled)
amounts and keep netting to zero; kind='bonus'/'penalty'/'adjustment' and
kind='reversal' entries are never scaled.

Timing semantics (deliberate, append-only): the percent is read when an
award entry is appended. Changing the setting later applies to LATER awards
only; already-appended entries are never rewritten. The participant-facing
percent is the current server value, and the ledger note on each scaled
entry records the percent that was actually applied.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import uuid7

# Mirrors migration 0037's seeded default; the DATABASE value is the single
# source of truth, this constant is only a read-fallback when no row exists.
DEFAULT_PENALTY_PERCENT = 25.0

# The opt-in (and therefore the penalty path) exists only on Levels 3-4.
# Levels 1-2 are HARD-blocked: no stage config, opt-in row or runtime setting
# can enable the clipboard there.
OPT_IN_MIN_LEVEL = 3

# Penalty is a percentage of that level's points.
MIN_PENALTY_PERCENT = 0.0
MAX_PENALTY_PERCENT = 100.0

COPY_PASTE_SETTINGS_TABLE = "app.copy_paste_settings"
COPY_PASTE_OPTINS_TABLE = "app.copy_paste_optins"


def penalty_percent(session: Session) -> float:
    """Current copy/paste penalty percent (single source of truth).

    Reads the singleton settings row; absent row -> DEFAULT_PENALTY_PERCENT.
    The value is always clamped to [0, 100]. A missing table or a denied
    read raises: scoring must fail loudly rather than silently apply a
    guessed penalty (the migration always creates and seeds the row).
    """
    row = session.execute(text(f"SELECT penalty_percent FROM {COPY_PASTE_SETTINGS_TABLE} WHERE id = TRUE")).first()  # nosec B608 - table name is a module constant, values are bound
    if row is None or row[0] is None:
        return DEFAULT_PENALTY_PERCENT
    return _clamp(float(row[0]))


def _clamp(value: float) -> float:
    return max(MIN_PENALTY_PERCENT, min(MAX_PENALTY_PERCENT, value))


def is_opted_in(session: Session, *, stage_id: str, team_id: str) -> bool:
    """True when this team has an accepted copy/paste opt-in for THIS level."""
    row = session.execute(
        text(
            f"SELECT 1 FROM {COPY_PASTE_OPTINS_TABLE} "  # nosec B608 - table name is a module constant, values are bound
            "WHERE stage_id = CAST(:s AS uuid) AND team_id = CAST(:t AS uuid) LIMIT 1"
        ),
        {"s": stage_id, "t": team_id},
    ).first()
    return row is not None


def score_multiplier(session: Session, *, stage_id: str, team_id: str) -> float:
    """Points multiplier for (stage, team): 1.0 normally, 1 - penalty/100 when opted in.

    Levels 1-2 are hard-blocked: even a stale opt-in row for their stage is
    ignored, so the penalty can never apply there.
    """
    stage = session.execute(
        text("SELECT kind, ordinal FROM app.stages WHERE id = CAST(:s AS uuid)"),
        {"s": stage_id},
    ).first()
    if stage is not None and str(stage[0]) == "level" and int(stage[1]) < OPT_IN_MIN_LEVEL:
        return 1.0
    if not is_opted_in(session, stage_id=stage_id, team_id=team_id):
        return 1.0
    return 1.0 - penalty_percent(session) / 100.0


def opt_in(
    session: Session,
    *,
    tenant_id: str,
    event_id: str,
    stage_id: str,
    team_id: str,
    actor_id: str,
) -> bool:
    """Record an accepted copy/paste opt-in for THIS level only.

    Idempotent: re-accepting the same level is a no-op. Returns True when a
    new record was created. The penalty percent is NOT stored on the record;
    it is read live from the single source of truth at scoring time, so an
    organizer's runtime change applies and nothing is hardcoded. The caller
    commits; the caller is responsible for audit + auth.
    """
    inserted = session.execute(
        text(
            f"INSERT INTO {COPY_PASTE_OPTINS_TABLE} "  # nosec B608 - table name is a module constant, values are bound
            "(id, tenant_id, event_id, stage_id, team_id, accepted_by, accepted_at) "
            "VALUES (CAST(:id AS uuid), CAST(:tenant AS uuid), CAST(:event AS uuid), "
            "CAST(:stage AS uuid), CAST(:team AS uuid), CAST(:actor AS uuid), now()) "
            "ON CONFLICT (stage_id, team_id) DO NOTHING RETURNING id"
        ),
        {
            "id": str(uuid7()),
            "tenant": tenant_id,
            "event": event_id,
            "stage": stage_id,
            "team": team_id,
            "actor": actor_id,
        },
    ).scalar_one_or_none()
    return inserted is not None


def optin_status(session: Session, *, stage_id: str, team_id: str) -> dict:
    """Participant-facing copy/paste state for one level.

    ``copy_paste_penalty_percent`` is the percent currently in effect (also
    shown before accepting, so the choice is informed);
    ``copy_paste_applied_penalty_percent`` is the same value only when the
    opt-in exists. Per-entry history stays in the ledger note, not here.
    """
    opted = is_opted_in(session, stage_id=stage_id, team_id=team_id)
    pct = penalty_percent(session)
    return {
        "copy_paste_blocked": not opted,
        "copy_paste_opted_in": opted,
        "copy_paste_penalty_percent": pct,
        # When blocked, this is what accepting would cost; when opted in, what
        # is already being applied to this level. Always server-computed.
        "copy_paste_applied_penalty_percent": pct if opted else 0.0,
    }


def hard_blocked_status(session: Session, *, stage_id: str, team_id: str) -> dict:
    """Copy/paste state for a hard-blocked level (1-2): never opted in.

    The server row is deliberately ignored: Levels 1-2 have no opt-in, so a
    stale record can neither enable the clipboard nor apply a penalty. The
    penalty percent is still reported so the disclosure remains honest about
    the runtime setting, but nothing is applied.
    """
    return {
        "copy_paste_blocked": True,
        "copy_paste_opted_in": False,
        "copy_paste_penalty_percent": penalty_percent(session),
        "copy_paste_applied_penalty_percent": 0.0,
    }
