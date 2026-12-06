"""Manual scoring backup: event scoring mode, cap policy and request validation.

This is the domain module behind the organizer manual scoring console
(``routers/admin_manual_scoring.py``) and the evaluator's manual-mode routing.
It owns the rules that must not be duplicated at the two call sites:

- the scoring-mode vocabulary (``automated`` / ``manual``) and the
  event-level read;
- the shape of a manual ledger request (award vs penalty vs adjustment);
- the cap policy: one award unit's frozen base points and the stage
  ``max_points`` ceiling, with an explicit, reasoned override.

It deliberately reads the app schema only. Ground truth stays in the evaluator
and the GT-authoring surface; the console shows the submission's own matched
bug code and the frozen stage unit mapping (Level 3/4 repair tickets), never
the answer key.

Import direction: routers and the evaluator import from this module; it must
never import ``app.routers``.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from .award_units import L4_UNIT_PREFIX, REPAIR_TICKETS_CONFIG_KEY
from .errors import ApiError

SCORING_MODES: tuple[str, ...] = ("automated", "manual")
DEFAULT_SCORING_MODE = "automated"

#: Components a manual award may pay. Mirrors the automated scoring model
#: (docs/SCORING_MODEL.md section 2) so a manual award lands in the same ledger
#: shape as an automated one.
AWARD_COMPONENTS: tuple[str, ...] = ("functional_test", "code_review", "evidence_report")
#: Ledger kinds a manual write may use. ``reversal`` is produced only by the
#: dedicated reverse endpoint, never chosen by the operator.
MANUAL_KINDS: tuple[str, ...] = ("award", "penalty", "adjustment")

#: The documented malpractice penalty cap is a fraction of the stage maximum
#: (docs/SCORING_MODEL.md section 4). Manual penalties keep the same ceiling.
PENALTY_CAP_FRACTION = 0.2

#: An override is a deliberate cap breach; the reason must say why, so a short
#: "ok" cannot stand in for an explanation.
OVERRIDE_REASON_MIN_CHARS = 10


def scoring_mode(session: Session, event_id: str) -> str:
    """Read the event's scoring mode, failing closed to automated for old rows."""
    mode = session.execute(
        text("SELECT scoring_mode FROM app.events WHERE id = CAST(:e AS uuid)"),
        {"e": event_id},
    ).scalar_one_or_none()
    return mode if mode in SCORING_MODES else DEFAULT_SCORING_MODE


def manual_scoring_active(session: Session, event_id: str) -> bool:
    """True when report submissions must route to human review."""
    return scoring_mode(session, event_id) == "manual"


def validate_mode(mode: str) -> str:
    if mode not in SCORING_MODES:
        raise ApiError("VALIDATION_ERROR", details={"mode": "Must be automated or manual."})
    return mode


def request_fingerprint(payload: dict[str, Any]) -> str:
    """Stable sha256 over a manual scoring request (idempotency replay check)."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def validate_entry_shape(
    *,
    kind: str,
    component: str,
    points: float,
    award_unit_id: str | None,
    override: bool,
    reason: str,
) -> None:
    """Validate one manual ledger request before any row is written.

    Award and penalty are kept strictly separate: an award is positive and
    uses a scoring component; a penalty is negative and uses the penalty
    component; an adjustment is a signed total with no award unit.
    """
    if kind not in MANUAL_KINDS:
        raise ApiError("VALIDATION_ERROR", details={"kind": "Must be award, penalty or adjustment."})
    if not math.isfinite(points) or points == 0:
        raise ApiError("VALIDATION_ERROR", details={"points": "Must be a finite, nonzero number."})
    if round(points, 2) != points:
        raise ApiError("VALIDATION_ERROR", details={"points": "At most two decimal places."})
    if abs(points) > 10000:
        raise ApiError("VALIDATION_ERROR", details={"points": "Must be within +/-10000."})
    if kind == "award":
        if component not in AWARD_COMPONENTS:
            raise ApiError(
                "VALIDATION_ERROR",
                details={"component": "An award must use functional_test, code_review or evidence_report."},
            )
        if points <= 0:
            raise ApiError("VALIDATION_ERROR", details={"points": "An award must be positive."})
        if not award_unit_id:
            raise ApiError("VALIDATION_ERROR", details={"award_unit_id": "An award requires its award unit."})
    elif kind == "penalty":
        if component != "penalty":
            raise ApiError("VALIDATION_ERROR", details={"component": "A penalty must use the penalty component."})
        if points >= 0:
            raise ApiError("VALIDATION_ERROR", details={"points": "A penalty must be negative."})
        if award_unit_id:
            raise ApiError("VALIDATION_ERROR", details={"award_unit_id": "A penalty has no award unit."})
    else:  # adjustment: a signed total
        if component != "adjustment":
            raise ApiError(
                "VALIDATION_ERROR", details={"component": "An adjustment must use the adjustment component."}
            )
        if award_unit_id:
            raise ApiError("VALIDATION_ERROR", details={"award_unit_id": "An adjustment has no award unit."})
    if override and len(reason.strip()) < OVERRIDE_REASON_MIN_CHARS:
        raise ApiError(
            "VALIDATION_ERROR",
            details={"reason": f"An override needs a reason of at least {OVERRIDE_REASON_MIN_CHARS} characters."},
        )


def stage_max_points(stage_config: dict | None) -> float | None:
    """The participant-safe stage ceiling, when the frozen config defines one."""
    raw = (stage_config or {}).get("max_points")
    if raw is None or isinstance(raw, bool):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) and value > 0 else None


def award_unit_base_points(session: Session, *, stage_id: str, award_unit_id: str) -> float | None:
    """Frozen base points for one award unit, when the stage config defines it.

    Level 3/4 stages freeze their repair-ticket mapping into the stage config
    (AUD-002); that is the only app-schema source of a unit's base value. For
    other stages the stage ceiling remains the hard cap and a per-unit
    override is explicit.
    """
    stage = (
        session.execute(
            text("SELECT kind, ordinal, config FROM app.stages WHERE id = CAST(:s AS uuid)"),
            {"s": stage_id},
        )
        .mappings()
        .first()
    )
    if stage is None or stage["kind"] != "level" or int(stage["ordinal"] or 0) not in (3, 4):
        return None
    tickets = (stage["config"] or {}).get(REPAIR_TICKETS_CONFIG_KEY)
    if not isinstance(tickets, dict):
        return None
    ticket = award_unit_id[len(L4_UNIT_PREFIX) :] if award_unit_id.startswith(L4_UNIT_PREFIX) else award_unit_id
    raw = tickets.get(ticket)
    if raw is None or isinstance(raw, bool):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) and value >= 0 else None


def team_award_total(session: Session, *, stage_id: str, team_id: str) -> float:
    """Net non-penalty, non-CTF ledger total for one team on one stage.

    Reversals net out. CTF/side-quest bonuses are excluded because they have
    their own cap and sit outside the evaluation-score ceiling.
    """
    return float(
        session.execute(
            text(
                "SELECT COALESCE(SUM(points), 0) FROM app.score_ledger_entries "
                "WHERE stage_id = CAST(:s AS uuid) AND team_id = CAST(:t AS uuid) "
                "AND kind <> 'penalty' AND component <> 'ctf_bonus'"
            ),
            {"s": stage_id, "t": team_id},
        ).scalar_one()
        or 0
    )


def team_penalty_total(session: Session, *, stage_id: str, team_id: str) -> float:
    """Net penalty magnitude already applied to one team on one stage.

    Reversals of penalties mirror the penalty component, so they net out here
    and a corrected penalty frees its cap room.
    """
    return -float(
        session.execute(
            text(
                "SELECT COALESCE(SUM(points), 0) FROM app.score_ledger_entries "
                "WHERE stage_id = CAST(:s AS uuid) AND team_id = CAST(:t AS uuid) "
                "AND (kind = 'penalty' OR (kind = 'reversal' AND component = 'penalty'))"
            ),
            {"s": stage_id, "t": team_id},
        ).scalar_one()
        or 0
    )


def check_caps(
    session: Session,
    *,
    stage: dict,
    team_id: str,
    kind: str,
    component: str,
    points: float,
    award_unit_id: str | None,
    override: bool,
) -> dict:
    """Enforce the unit and stage caps; return the cap context for the audit note.

    Raises ``VALIDATION_ERROR`` with a readable ``cap`` detail unless the
    caller passed ``override=true``. Override never bypasses validation of the
    request shape or the append-only ledger; it only records that an operator
    consciously exceeded a cap with a reason.
    """
    stage_id = str(stage["id"])
    stage_max = stage_max_points(stage["config"])
    result: dict[str, Any] = {"stage_max": stage_max, "unit_max": None, "override_applied": False}
    breached: list[dict[str, Any]] = []

    if kind == "award" and award_unit_id:
        unit_max = award_unit_base_points(session, stage_id=stage_id, award_unit_id=award_unit_id)
        result["unit_max"] = unit_max
        if unit_max is not None and points > unit_max:
            breached.append(
                {
                    "cap": "unit",
                    "award_unit_id": award_unit_id,
                    "max": unit_max,
                    "requested": points,
                }
            )
    if stage_max is not None:
        if kind == "penalty":
            cap = round(stage_max * PENALTY_CAP_FRACTION, 2)
            current = team_penalty_total(session, stage_id=stage_id, team_id=team_id)
            if current + abs(points) > cap:
                breached.append(
                    {
                        "cap": "penalty",
                        "max": cap,
                        "current": round(current, 2),
                        "requested": abs(points),
                    }
                )
        elif points > 0:
            current = team_award_total(session, stage_id=stage_id, team_id=team_id)
            if current + points > stage_max:
                breached.append(
                    {
                        "cap": "stage",
                        "max": stage_max,
                        "current": round(current, 2),
                        "requested": points,
                    }
                )
    if breached and not override:
        raise ApiError(
            "VALIDATION_ERROR",
            details={
                "cap": breached[0],
                "hint": "Retry with override=true and a reason explaining why the cap must be exceeded.",
            },
        )
    result["override_applied"] = bool(breached and override)
    result["breached"] = breached
    return result
