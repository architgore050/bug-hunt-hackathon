"""Walk-in team Level 1 head start (DEC-6 walk-in registration).

A team whose first member is registered at the walk-in desk while Level 1 is
running is credited the average Level 1 points earned by the other teams. The
credit is an append-only ledger adjustment (never an UPDATE), recorded once
per team, and the team's members start at Level 2 while Level 1 stays
revisitable until they finish it.

Average semantics (decided here, server-owned):

- Per-team Level 1 points are the net ledger sum for the Level 1 stage.
  Walk-in credit entries themselves are excluded, so one walk-in never
  inflates the average of the next.
- The average runs over the OTHER teams that have any Level 1 ledger
  activity. A team that has earned nothing yet is not a useful reference and
  would drag the average toward zero early in the round; with no such team
  the average is 0 (the documented empty case).
- The credit tops the joining team up to the average:
  ``max(0, average - own Level 1 points)``. A team that already earned
  something is never pushed above the average and never receives a negative
  credit; a team above the average receives a 0 marker entry.
- Amounts are rounded half-up to 2 decimals (the ledger's NUMERIC(10,2)
  precision), so ties and repeating fractions are deterministic.

Every team gets exactly one marker entry (reason ``WALKIN_L1_AVERAGE``),
including the 0-credit case, so a retry or a second registration can never
double-credit. The caller must hold the team row lock while this runs; the
walk-in registration route locks the target team before the member insert.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

from . import scoring
from .audit import audit_write

# Reason code of the marker/credit entry. The ledger is append-only, so this
# code is also the idempotency key: at most one entry per (event, team).
WALKIN_L1_REASON = "WALKIN_L1_AVERAGE"

_CENTS = Decimal("0.01")


def level1_stage(session: Session, event_id: str) -> dict | None:
    """The event's Level 1 stage row, or None when levels are not configured."""
    row = (
        session.execute(
            text(
                "SELECT st.id, st.status, st.starts_at, st.ends_at, st.grace_seconds, "
                "e.status AS event_status FROM app.stages st JOIN app.events e ON e.id = st.event_id "
                "WHERE st.event_id = CAST(:e AS uuid) AND st.kind = 'level' AND st.ordinal = 1"
            ),
            {"e": event_id},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def level1_in_progress(session: Session, event_id: str, now) -> dict | None:
    """The Level 1 stage when it is running at ``now`` (DB clock), else None.

    "During Level 1" mirrors the participant gate: armed/active/paused, the
    start time has passed (when one is set), and the stage-wide effective end
    plus grace has not passed. Joining after Level 1 ends therefore follows
    the existing behaviour (no credit, no head start).
    """
    stage = level1_stage(session, event_id)
    if stage is None or stage["event_status"] not in ("ready", "live", "closed"):
        return None
    if stage["status"] not in ("armed", "active", "paused"):
        return None
    # A paused stage stops its clock, exactly like the participant gate, so a
    # pause neither opens the round early nor closes it late.
    if stage["status"] != "paused" and stage["starts_at"] is not None and now < stage["starts_at"]:
        return None
    if stage["ends_at"] is not None:
        adjustment = session.execute(
            text(
                "SELECT COALESCE(SUM(delta_seconds), 0) FROM app.time_adjustments "
                "WHERE stage_id = CAST(:s AS uuid) AND user_id IS NULL"
            ),
            {"s": str(stage["id"])},
        ).scalar_one()
        eff_end = stage["ends_at"] + timedelta(seconds=int(adjustment or 0) + int(stage["grace_seconds"] or 0))
        if now > eff_end:
            return None
    return stage


def _team_level1_sums(session: Session, event_id: str, stage_id: str) -> dict[str, Decimal]:
    """Per-team net Level 1 points, excluding walk-in credit entries.

    Reversals OF a walk-in credit are excluded too (they reverse an entry the
    average already ignores), so an organizer correction of a walk-in credit
    never distorts the next walk-in's average.
    """
    rows = session.execute(
        text(
            "SELECT e.team_id, SUM(e.points) AS total FROM app.score_ledger_entries e "
            "WHERE e.event_id = CAST(:e AS uuid) AND e.stage_id = CAST(:s AS uuid) "
            "AND e.reason_code <> :reason "
            "AND NOT EXISTS (SELECT 1 FROM app.score_ledger_entries w "
            "                WHERE w.id = e.reverses_entry_id AND w.reason_code = :reason) "
            "GROUP BY e.team_id"
        ),
        {"e": event_id, "s": stage_id, "reason": WALKIN_L1_REASON},
    ).all()
    return {str(row[0]): Decimal(str(row[1] or 0)) for row in rows}


def average_level1_points(session: Session, event_id: str, stage_id: str, exclude_team_id: str) -> tuple[Decimal, int]:
    """Average Level 1 points of the other teams with activity, and how many counted."""
    sums = _team_level1_sums(session, event_id, stage_id)
    others = [total for team_id, total in sums.items() if team_id != str(exclude_team_id)]
    if not others:
        return Decimal("0"), 0
    average = sum(others, Decimal("0")) / Decimal(len(others))
    return average.quantize(_CENTS, rounding=ROUND_HALF_UP), len(others)


def team_level1_points(session: Session, event_id: str, stage_id: str, team_id: str) -> Decimal:
    """The team's own Level 1 net, excluding walk-in credit entries."""
    return _team_level1_sums(session, event_id, stage_id).get(str(team_id), Decimal("0"))


def credit_exists(session: Session, event_id: str, team_id: str) -> bool:
    """Whether this team already has its walk-in marker (reversed or not).

    Deliberately ignores reversal: the credit is applied once per team, and a
    later organizer reversal of the adjustment is a correction, not an
    invitation to re-credit on the next registration.
    """
    row = session.execute(
        text(
            "SELECT 1 FROM app.score_ledger_entries "
            "WHERE event_id = CAST(:e AS uuid) AND team_id = CAST(:t AS uuid) "
            "AND reason_code = :reason LIMIT 1"
        ),
        {"e": event_id, "t": team_id, "reason": WALKIN_L1_REASON},
    ).first()
    return row is not None


def ensure_team_credit(
    session: Session,
    *,
    tenant_id: str,
    event_id: str,
    team_id: str,
    stage_id: str,
    actor_id: str,
    actor_role: str,
    request_id: str,
) -> dict:
    """Apply the once-per-team Level 1 average credit (idempotent).

    Returns ``{applied, average, teams_counted, own_points, credit, entry_id}``.
    ``applied`` is False when the marker already existed. The caller holds the
    team row lock, so the check-then-insert cannot race another registration.
    """
    if credit_exists(session, event_id, team_id):
        return {"applied": False}
    average, teams_counted = average_level1_points(session, event_id, stage_id, team_id)
    own_points = team_level1_points(session, event_id, stage_id, team_id)
    credit = max(Decimal("0"), average - own_points).quantize(_CENTS, rounding=ROUND_HALF_UP)
    note = (
        f"walk-in Level 1 average: {average} across {teams_counted} team(s); "
        f"own Level 1 points {own_points}; credited {credit}"
    )
    entry_id = scoring.add_ledger_entry(
        session,
        tenant_id=tenant_id,
        event_id=event_id,
        stage_id=stage_id,
        team_id=team_id,
        component="adjustment",
        kind="adjustment",
        points=float(credit),
        reason_code=WALKIN_L1_REASON,
        actor_id=actor_id,
        note=note,
    )
    # app_session runs with autoflush=False: flush the ORM-appended ledger row
    # now so the caller's same-transaction marker re-read (and any snapshot
    # total) sees it.
    session.flush()
    audit_write(
        session,
        actor_id=actor_id,
        actor_role=actor_role,
        action="team.walkin_level1_credit",
        entity_type="team",
        entity_id=team_id,
        request_id=request_id,
        details={
            "average": str(average),
            "teams_counted": teams_counted,
            "own_points": str(own_points),
            "credit": str(credit),
            "ledger_entry_id": entry_id,
        },
        event_scope=f"event:{event_id}",
    )
    return {
        "applied": True,
        "average": str(average),
        "teams_counted": teams_counted,
        "own_points": str(own_points),
        "credit": str(credit),
        "entry_id": entry_id,
    }
