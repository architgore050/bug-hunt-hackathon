"""Organizer manual scoring console (event-day backup).

Owner intent: if the automated scoring pipeline goes badly wrong at the end
of the event, organizers must be able to take over scoring by hand, safely
and reversibly. This router is mounted only on the staff app (see
``staff_app.STAFF_ROUTERS``) and is tenant/event scoped like every other
admin surface.

Design contract:

- The event scoring mode (``automated``/``manual``) is event-scoped and
  step-up protected to change. In manual mode the evaluator routes report
  submissions to human review instead of auto-scoring (see
  ``evaluator.evaluate_submission`` / ``evaluator_level``).
- Every manual score is an APPEND-ONLY ledger entry with the actor and reason
  recorded. Corrections are reversal entries that reference the original;
  nothing is ever UPDATEd or DELETEd in the ledger (AGENTS invariant 3).
- Caps are enforced before the write: a unit's frozen base points (Level 3/4
  repair tickets), the stage ``max_points`` ceiling and the documented
  penalty fraction. Exceeding one requires ``override=true`` plus a reason
  explaining why.
- Writes are idempotent: ``Idempotency-Key`` reserves a row in
  ``app.manual_score_actions``; a replay returns the original ledger entry and
  a same-key/different-body retry is an ``IDEMPOTENCY_CONFLICT``.
- New scores require an active (or later) stage that is not yet published.
  Reversals are the post-publication correction path and queue the same
  public snapshot refresh as dispute/manual corrections.

Ground truth never enters this module: the console shows the submission's own
matched bug code and the frozen stage unit mapping, not the answer key.
"""

from __future__ import annotations

import math
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text

from ..audit import audit_write
from ..award_units import resolve_stage_tickets
from ..db import app_session, uuid7
from ..deps import Principal, require_organizer, step_up_verified
from ..errors import ApiError, require_reason
from ..manual_scoring import (
    SCORING_MODES,
    check_caps,
    request_fingerprint,
    scoring_mode,
    validate_entry_shape,
    validate_mode,
)
from ..scoring import add_ledger_entry, reverse_ledger_entry
from ..snapshot import refresh_public_snapshot_if_published
from ..tenancy import require_event_in_tenant, require_stage_in_tenant, require_team_in_tenant, require_tenant

router = APIRouter(tags=["admin"])

#: New scores are allowed once the stage is running and until publication.
#: Reversals are the documented post-publication correction path.
SCOREABLE_STAGE_STATUSES = ("active", "paused", "ended", "evaluating")
#: Submission statuses a manual console may display; all are valid filters.
SUBMISSION_STATUSES = (
    "received",
    "matched_auto",
    "needs_review",
    "in_review",
    "decided",
    "rejected_auto",
    "duplicate",
    "disputed",
    "ledgered",
)
IDEMPOTENCY_MIN = 8
IDEMPOTENCY_MAX = 80

_ACTION_FOR_KIND = {"award": "award", "penalty": "penalty", "adjustment": "adjustment"}
_AUDIT_FOR_KIND = {
    "award": "scoring.manual_award",
    "penalty": "scoring.manual_penalty",
    "adjustment": "scoring.manual_adjustment",
}
_REASON_FOR_KIND = {
    "award": "MANUAL_AWARD",
    "penalty": "MANUAL_PENALTY",
    "adjustment": "MANUAL_ADJUSTMENT",
}


def _require_uuid(value: str | None, field: str) -> str:
    if not value:
        raise ApiError("VALIDATION_ERROR", details={field: "Required."})
    try:
        uuid.UUID(value)
    except ValueError as err:
        raise ApiError("VALIDATION_ERROR", details={field: "Must be a valid UUID."}) from err
    return value


def _idempotency_key(request: Request) -> str:
    key = request.headers.get("Idempotency-Key", "")
    if not IDEMPOTENCY_MIN <= len(key) <= IDEMPOTENCY_MAX:
        raise ApiError(
            "VALIDATION_ERROR",
            details={"Idempotency-Key": f"Required, {IDEMPOTENCY_MIN}-{IDEMPOTENCY_MAX} characters."},
        )
    return key


def _validated_points(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ApiError("VALIDATION_ERROR", details={"points": "Must be a finite number."})
    points = float(value)
    if not math.isfinite(points):
        raise ApiError("VALIDATION_ERROR", details={"points": "Must be a finite number."})
    return points


def _reserve_action(
    session,
    *,
    tenant_id: str,
    event_id: str,
    actor_id: str,
    idempotency_key: str,
    fingerprint: str,
    action: str,
) -> tuple[str, str | None, bool]:
    """Reserve an idempotency key; return (row id, existing ledger id, replay)."""
    reserved = session.execute(
        text(
            "INSERT INTO app.manual_score_actions "
            "(id, tenant_id, event_id, actor_id, idempotency_key, request_hash, action) "
            "VALUES (CAST(:id AS uuid), CAST(:tenant AS uuid), CAST(:event AS uuid), CAST(:actor AS uuid), "
            ":key, :hash, :action) "
            "ON CONFLICT (event_id, idempotency_key) DO NOTHING RETURNING id"
        ),
        {
            "id": str(uuid7()),
            "tenant": tenant_id,
            "event": event_id,
            "actor": actor_id,
            "key": idempotency_key,
            "hash": fingerprint,
            "action": action,
        },
    ).first()
    if reserved is not None:
        return str(reserved[0]), None, False
    existing = (
        session.execute(
            text(
                "SELECT id, request_hash, ledger_entry_id FROM app.manual_score_actions "
                "WHERE event_id = CAST(:event AS uuid) AND idempotency_key = :key"
            ),
            {"event": event_id, "key": idempotency_key},
        )
        .mappings()
        .one()
    )
    if existing["request_hash"] != fingerprint:
        raise ApiError(
            "IDEMPOTENCY_CONFLICT",
            details={"idempotency_key": "This key was already used for a different manual scoring request."},
        )
    if existing["ledger_entry_id"] is None:
        raise ApiError(
            "IDEMPOTENCY_CONFLICT",
            details={"idempotency_key": "The earlier request did not complete; retry with a new key."},
        )
    return str(existing["id"]), str(existing["ledger_entry_id"]), True


def _link_action(session, action_id: str, ledger_entry_id: str) -> None:
    session.execute(
        text("UPDATE app.manual_score_actions SET ledger_entry_id = CAST(:entry AS uuid) WHERE id = CAST(:id AS uuid)"),
        {"entry": ledger_entry_id, "id": action_id},
    )


def _entry_payload(session, entry_id: str) -> dict:
    row = (
        session.execute(
            text(
                "SELECT id, stage_id, team_id, submission_id, award_unit_id, component, kind, points, "
                "reason_code, actor_id, reverses_entry_id, note, created_at "
                "FROM app.score_ledger_entries WHERE id = CAST(:id AS uuid)"
            ),
            {"id": entry_id},
        )
        .mappings()
        .one()
    )
    return {
        "id": str(row["id"]),
        "stage_id": str(row["stage_id"]),
        "team_id": str(row["team_id"]),
        "submission_id": str(row["submission_id"]) if row["submission_id"] else None,
        "award_unit_id": row["award_unit_id"],
        "component": row["component"],
        "kind": row["kind"],
        "points": float(row["points"]),
        "reason_code": row["reason_code"],
        "actor_id": str(row["actor_id"]) if row["actor_id"] else None,
        "reverses_entry_id": str(row["reverses_entry_id"]) if row["reverses_entry_id"] else None,
        "note": row["note"],
        "created_at": row["created_at"],
    }


# --- scoring mode -------------------------------------------------------------


@router.get("/admin/events/{event_id}/scoring-mode")
def get_scoring_mode(event_id: str, p: Principal = Depends(require_organizer)):
    """Current event scoring mode plus the last switch and manual entry count."""
    with app_session() as s:
        tid = require_tenant(s, p.tenant_id)
        event = require_event_in_tenant(s, event_id, tid)
        mode = scoring_mode(s, str(event["id"]))
        last = (
            s.execute(
                text(
                    "SELECT ts, actor_id, details FROM audit.entries "
                    "WHERE event_scope = :scope AND action = 'event.scoring_mode_changed' "
                    "ORDER BY seq DESC LIMIT 1"
                ),
                {"scope": f"event:{event['id']}"},
            )
            .mappings()
            .first()
        )
        manual_entries = int(
            s.execute(
                text(
                    "SELECT count(*) FROM app.score_ledger_entries "
                    "WHERE event_id = CAST(:e AS uuid) AND reason_code IN ('MANUAL_AWARD','MANUAL_PENALTY','MANUAL_ADJUSTMENT')"
                ),
                {"e": str(event["id"])},
            ).scalar_one()
        )
    return {
        "event_id": str(event["id"]),
        "scoring_mode": mode,
        "modes": list(SCORING_MODES),
        "manual_entry_count": manual_entries,
        "last_changed_at": last["ts"] if last else None,
        "last_changed_by": str(last["actor_id"]) if last and last["actor_id"] else None,
        "last_reason": (last["details"] or {}).get("reason") if last else None,
    }


class ScoringModeIn(BaseModel):
    mode: str
    reason: str = Field(min_length=5, max_length=500)


@router.post("/admin/events/{event_id}/scoring-mode")
def set_scoring_mode(event_id: str, body: ScoringModeIn, request: Request, p: Principal = Depends(step_up_verified)):
    """Switch automated/manual scoring for one event (step-up, audited, idempotent)."""
    mode = validate_mode(body.mode)
    reason = require_reason(body.reason)
    with app_session() as s:
        tid = require_tenant(s, p.tenant_id)
        event = require_event_in_tenant(s, event_id, tid)
        # Lock the event row for the read-modify-write so two concurrent
        # switches cannot both report the same "from" mode in the audit chain.
        current = s.execute(
            text(
                "SELECT scoring_mode FROM app.events "
                "WHERE id = CAST(:e AS uuid) AND tenant_id = CAST(:t AS uuid) FOR UPDATE"
            ),
            {"e": str(event["id"]), "t": tid},
        ).scalar_one()
        if current not in SCORING_MODES:
            current = "automated"
        if current == mode:
            return {"ok": True, "scoring_mode": mode, "changed": False}
        s.execute(
            text(
                "UPDATE app.events SET scoring_mode = :mode "
                "WHERE id = CAST(:e AS uuid) AND tenant_id = CAST(:t AS uuid)"
            ),
            {"mode": mode, "e": str(event["id"]), "t": tid},
        )
        audit_write(
            s,
            actor_id=p.id,
            actor_role=p.role,
            action="event.scoring_mode_changed",
            entity_type="event",
            entity_id=str(event["id"]),
            request_id=request.state.request_id,
            details={"from": current, "to": mode, "reason": reason},
            event_scope=f"event:{event['id']}",
        )
    return {"ok": True, "scoring_mode": mode, "changed": True}


# --- submission browser -------------------------------------------------------


@router.get("/admin/events/{event_id}/manual-scoring/submissions")
def list_manual_submissions(
    event_id: str,
    stage_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    p: Principal = Depends(require_organizer),
):
    """Event-scoped submission list with the participant report as plain data."""
    if status is not None and status not in SUBMISSION_STATUSES:
        raise ApiError(
            "VALIDATION_ERROR",
            details={"status": f"Must be one of: {', '.join(SUBMISSION_STATUSES)}."},
        )
    with app_session() as s:
        tid = require_tenant(s, p.tenant_id)
        event = require_event_in_tenant(s, event_id, tid)
        clauses = ["s.event_id = CAST(:e AS uuid)"]
        binds: dict[str, Any] = {"e": str(event["id"]), "n": limit, "o": offset}
        if stage_id is not None:
            stage = require_stage_in_tenant(s, stage_id, tid)
            if str(stage["event_id"]) != str(event["id"]):
                raise ApiError("VALIDATION_ERROR", details={"stage_id": "Stage must belong to the event."})
            clauses.append("s.stage_id = CAST(:stage AS uuid)")
            binds["stage"] = str(stage["id"])
        if status is not None:
            clauses.append("s.status = :status")
            binds["status"] = status
        where = " AND ".join(clauses)
        total = s.execute(
            text(f"SELECT count(*) FROM app.submissions s WHERE {where}"),  # nosec B608  # static predicates, values bound
            binds,
        ).scalar_one()
        rows = (
            s.execute(
                text(
                    "SELECT s.id, s.stage_id, st.name AS stage_name, s.kind, s.title, s.status, "
                    "s.team_id, t.name AS team_name, s.author_id, u.email AS author_email, s.received_at, "
                    "s.matched_bug_code, s.points_visible, s.evaluation_state, s.payload, s.file_path, "
                    "s.line_start, s.line_end, s.category "
                    f"FROM app.submissions s JOIN app.stages st ON st.id = s.stage_id "  # nosec B608
                    "LEFT JOIN app.teams t ON t.id = s.team_id LEFT JOIN app.users u ON u.id = s.author_id "
                    f"WHERE {where} ORDER BY s.received_at DESC, s.id DESC LIMIT :n OFFSET :o"
                ),
                binds,
            )
            .mappings()
            .all()
        )
    return {
        "submissions": [
            {
                "id": str(r["id"]),
                "stage_id": str(r["stage_id"]),
                "stage_name": r["stage_name"],
                "kind": r["kind"],
                "title": r["title"],
                "status": r["status"],
                "team_id": str(r["team_id"]) if r["team_id"] else None,
                "team_name": r["team_name"],
                "author_id": str(r["author_id"]),
                "author_email": r["author_email"],
                "received_at": r["received_at"],
                "matched_bug_code": r["matched_bug_code"],
                "points_visible": float(r["points_visible"] or 0),
                "evaluation_state": r["evaluation_state"],
                "payload": r["payload"],
                "file_path": r["file_path"],
                "line_start": r["line_start"],
                "line_end": r["line_end"],
                "category": r["category"],
            }
            for r in rows
        ],
        "total": int(total),
        "limit": limit,
        "offset": offset,
    }


@router.get("/admin/events/{event_id}/manual-scoring/submissions/{submission_id}")
def manual_submission_detail(event_id: str, submission_id: str, p: Principal = Depends(require_organizer)):
    """One submission with its report, ledger history and frozen unit options."""
    with app_session() as s:
        tid = require_tenant(s, p.tenant_id)
        event = require_event_in_tenant(s, event_id, tid)
        sub = (
            s.execute(
                text(
                    "SELECT s.id, s.stage_id, st.name AS stage_name, st.kind AS stage_kind, st.ordinal AS stage_ordinal, "
                    "s.kind, s.title, s.status, s.team_id, t.name AS team_name, s.author_id, u.email AS author_email, "
                    "s.received_at, s.matched_bug_code, s.points_visible, s.evaluation_state, s.payload, "
                    "s.file_path, s.line_start, s.line_end, s.category "
                    "FROM app.submissions s JOIN app.stages st ON st.id = s.stage_id "
                    "LEFT JOIN app.teams t ON t.id = s.team_id LEFT JOIN app.users u ON u.id = s.author_id "
                    "WHERE s.id = CAST(:sub AS uuid) AND s.event_id = CAST(:e AS uuid)"
                ),
                {"sub": submission_id, "e": str(event["id"])},
            )
            .mappings()
            .first()
        )
        if sub is None:
            raise ApiError("NOT_FOUND")
        ledger = (
            s.execute(
                text(
                    "SELECT id, award_unit_id, component, kind, points, reason_code, actor_id, "
                    "reverses_entry_id, note, created_at FROM app.score_ledger_entries "
                    "WHERE submission_id = CAST(:sub AS uuid) ORDER BY created_at, id"
                ),
                {"sub": submission_id},
            )
            .mappings()
            .all()
        )
        units: list[dict] = []
        if sub["stage_kind"] == "level" and int(sub["stage_ordinal"] or 0) in (3, 4):
            try:
                units = [
                    {"award_unit_id": u.award_unit_id, "base_points": u.base_points}
                    for u in resolve_stage_tickets(s, str(sub["stage_id"]))
                ]
            except ApiError:
                units = []
    return {
        "submission": {
            "id": str(sub["id"]),
            "stage_id": str(sub["stage_id"]),
            "stage_name": sub["stage_name"],
            "kind": sub["kind"],
            "title": sub["title"],
            "status": sub["status"],
            "team_id": str(sub["team_id"]) if sub["team_id"] else None,
            "team_name": sub["team_name"],
            "author_id": str(sub["author_id"]),
            "author_email": sub["author_email"],
            "received_at": sub["received_at"],
            "matched_bug_code": sub["matched_bug_code"],
            "points_visible": float(sub["points_visible"] or 0),
            "evaluation_state": sub["evaluation_state"],
            "payload": sub["payload"],
            "file_path": sub["file_path"],
            "line_start": sub["line_start"],
            "line_end": sub["line_end"],
            "category": sub["category"],
        },
        "ledger_entries": [
            {
                "id": str(r["id"]),
                "award_unit_id": r["award_unit_id"],
                "component": r["component"],
                "kind": r["kind"],
                "points": float(r["points"]),
                "reason_code": r["reason_code"],
                "actor_id": str(r["actor_id"]) if r["actor_id"] else None,
                "reverses_entry_id": str(r["reverses_entry_id"]) if r["reverses_entry_id"] else None,
                "note": r["note"],
                "created_at": r["created_at"],
            }
            for r in ledger
        ],
        "award_units": units,
    }


# --- append a manual score ----------------------------------------------------


class ManualEntryIn(BaseModel):
    submission_id: str | None = None
    stage_id: str | None = None
    team_id: str | None = None
    award_unit_id: str | None = Field(default=None, max_length=80)
    component: str = Field(min_length=1, max_length=30)
    kind: str = Field(min_length=1, max_length=20)
    # object: a float-typed field would coerce JSON true to 1.0 before the
    # boolean rejection; _validated_points validates the raw value.
    points: object
    reason: str = Field(min_length=5, max_length=500)
    override: bool = False

    @field_validator("points", mode="before")
    @classmethod
    def _points_not_bool(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("points must be a finite number, not a boolean")
        return value


@router.post("/admin/events/{event_id}/manual-scoring/entries")
def append_manual_entry(event_id: str, body: ManualEntryIn, request: Request, p: Principal = Depends(step_up_verified)):
    """Append one manual award/penalty/adjustment to the immutable ledger."""
    points = _validated_points(body.points)
    reason = require_reason(body.reason)
    validate_entry_shape(
        kind=body.kind,
        component=body.component,
        points=points,
        award_unit_id=body.award_unit_id,
        override=body.override,
        reason=reason,
    )
    idempotency_key = _idempotency_key(request)
    fingerprint = request_fingerprint(
        {
            "event_id": event_id,
            "submission_id": body.submission_id,
            "stage_id": body.stage_id,
            "team_id": body.team_id,
            "award_unit_id": body.award_unit_id,
            "component": body.component,
            "kind": body.kind,
            "points": points,
            "reason": reason,
            "override": body.override,
        }
    )
    with app_session() as s:
        tid = require_tenant(s, p.tenant_id)
        event = require_event_in_tenant(s, event_id, tid)
        submission_id = _require_uuid(body.submission_id, "submission_id") if body.submission_id else None
        if submission_id is not None:
            sub = (
                s.execute(
                    text(
                        "SELECT s.id, s.stage_id, s.team_id, s.kind, s.event_id "
                        "FROM app.submissions s WHERE s.id = CAST(:sub AS uuid) AND s.event_id = CAST(:e AS uuid)"
                    ),
                    {"sub": submission_id, "e": str(event["id"])},
                )
                .mappings()
                .first()
            )
            if sub is None:
                raise ApiError("NOT_FOUND")
            if sub["team_id"] is None or sub["kind"] not in ("bug_report", "level_report", "level_artifact"):
                raise ApiError("VALIDATION_ERROR", details={"submission_id": "Submission is not manually scoreable."})
            stage_id = str(sub["stage_id"])
            team_id = str(sub["team_id"])
            if body.stage_id not in (None, stage_id) or body.team_id not in (None, team_id):
                raise ApiError(
                    "VALIDATION_ERROR",
                    details={"submission_id": "stage_id/team_id must match the submission when both are sent."},
                )
        else:
            stage_id = _require_uuid(body.stage_id, "stage_id")
            team_id = _require_uuid(body.team_id, "team_id")
            stage = require_stage_in_tenant(s, stage_id, tid)
            team = require_team_in_tenant(s, team_id, tid)
            if str(stage["event_id"]) != str(event["id"]) or str(team["event_id"]) != str(event["id"]):
                raise ApiError("VALIDATION_ERROR", details={"stage_id": "Stage and team must belong to the event."})
        # Lock the stage row: serializes cap reads against other manual writes
        # and against the evaluator's stage FOR SHARE publication gate.
        stage = (
            s.execute(
                text(
                    "SELECT id, event_id, status, config, results_published_at FROM app.stages "
                    "WHERE id = CAST(:stage AS uuid) AND event_id = CAST(:e AS uuid) FOR UPDATE"
                ),
                {"stage": stage_id, "e": str(event["id"])},
            )
            .mappings()
            .first()
        )
        if stage is None:
            raise ApiError("NOT_FOUND")
        if scoring_mode(s, str(event["id"])) != "manual":
            raise ApiError(
                "VALIDATION_ERROR",
                details={"scoring_mode": "Switch the event to manual scoring before using this console."},
            )
        if stage["results_published_at"] is not None:
            raise ApiError(
                "VALIDATION_ERROR",
                details={"stage": "Results are published; append a reversal entry instead."},
            )
        if stage["status"] not in SCOREABLE_STAGE_STATUSES:
            raise ApiError(
                "VALIDATION_ERROR",
                details={"stage": "Manual scoring starts when the stage is active.", "status": stage["status"]},
            )
        action_id, existing_entry, replay = _reserve_action(
            s,
            tenant_id=tid,
            event_id=str(event["id"]),
            actor_id=p.id,
            idempotency_key=idempotency_key,
            fingerprint=fingerprint,
            action=_ACTION_FOR_KIND[body.kind],
        )
        if replay:
            return {"ok": True, "replayed": True, "entry": _entry_payload(s, existing_entry)}
        caps = check_caps(
            s,
            stage=dict(stage),
            team_id=team_id,
            kind=body.kind,
            component=body.component,
            points=points,
            award_unit_id=body.award_unit_id,
            override=body.override,
        )
        note = reason
        if caps["override_applied"]:
            note = f"[OVERRIDE] {reason}"
        entry_id = add_ledger_entry(
            s,
            tenant_id=tid,
            event_id=str(event["id"]),
            stage_id=stage_id,
            team_id=team_id,
            component=body.component,
            kind=body.kind,
            points=points,
            reason_code=_REASON_FOR_KIND[body.kind],
            submission_id=submission_id,
            award_unit_id=body.award_unit_id,
            actor_id=p.id,
            note=note,
            dedupe_award=body.kind == "award",
        )
        if entry_id is None:
            raise ApiError(
                "IDEMPOTENCY_CONFLICT",
                details={
                    "award_unit_id": "This award unit/component is already paid for the submission; reverse it first."
                },
            )
        # app_session runs with autoflush=False: flush the ORM-appended ledger
        # row now so the idempotency link and the response read see it.
        s.flush()
        _link_action(s, action_id, entry_id)
        audit_write(
            s,
            actor_id=p.id,
            actor_role=p.role,
            action=_AUDIT_FOR_KIND[body.kind],
            entity_type="score_ledger_entry",
            entity_id=entry_id,
            request_id=request.state.request_id,
            details={
                "ledger_entry_id": entry_id,
                "stage_id": stage_id,
                "team_id": team_id,
                "submission_id": submission_id,
                "award_unit_id": body.award_unit_id,
                "component": body.component,
                "kind": body.kind,
                "points": points,
                "reason": reason,
                "override": body.override,
                "cap": caps,
                "idempotency_key": idempotency_key,
            },
            event_scope=f"event:{event['id']}",
        )
        entry = _entry_payload(s, entry_id)
    return {
        "ok": True,
        "replayed": False,
        "override_applied": caps["override_applied"],
        "entry": entry,
    }


# --- reverse a manual score ---------------------------------------------------


class ReverseIn(BaseModel):
    reason: str = Field(min_length=5, max_length=500)


@router.post("/admin/events/{event_id}/manual-scoring/entries/{entry_id}/reverse")
def reverse_manual_entry(
    event_id: str,
    entry_id: str,
    body: ReverseIn,
    request: Request,
    p: Principal = Depends(step_up_verified),
):
    """Append the reversal entry for a manual score (idempotent, audited).

    Allowed after publication: this is the correction path. The original row
    is never modified; the reversal references it and nets to zero.
    """
    reason = require_reason(body.reason)
    idempotency_key = _idempotency_key(request)
    entry_id = _require_uuid(entry_id, "entry_id")
    fingerprint = request_fingerprint({"event_id": event_id, "entry_id": entry_id, "reason": reason})
    with app_session() as s:
        tid = require_tenant(s, p.tenant_id)
        event = require_event_in_tenant(s, event_id, tid)
        # FOR UPDATE on the immutable row is a lock only (never a mutation):
        # it serializes two concurrent reversal requests for the same entry.
        original = (
            s.execute(
                text(
                    "SELECT id, stage_id, kind, reverses_entry_id, reason_code FROM app.score_ledger_entries "
                    "WHERE id = CAST(:entry AS uuid) AND event_id = CAST(:e AS uuid) AND tenant_id = CAST(:t AS uuid) "
                    "FOR UPDATE"
                ),
                {"entry": entry_id, "e": str(event["id"]), "t": tid},
            )
            .mappings()
            .first()
        )
        if original is None:
            raise ApiError("NOT_FOUND")
        if original["kind"] == "reversal" or original["reverses_entry_id"] is not None:
            raise ApiError(
                "VALIDATION_ERROR",
                details={"entry_id": "A reversal entry cannot itself be reversed."},
            )
        action_id, existing_entry, replay = _reserve_action(
            s,
            tenant_id=tid,
            event_id=str(event["id"]),
            actor_id=p.id,
            idempotency_key=idempotency_key,
            fingerprint=fingerprint,
            action="reversal",
        )
        if replay:
            return {"ok": True, "replayed": True, "reversal_entry": _entry_payload(s, existing_entry)}
        already = s.execute(
            text("SELECT id FROM app.score_ledger_entries WHERE reverses_entry_id = CAST(:entry AS uuid) LIMIT 1"),
            {"entry": entry_id},
        ).scalar_one_or_none()
        if already is not None:
            _link_action(s, action_id, str(already))
            return {
                "ok": True,
                "replayed": False,
                "already_reversed": True,
                "reversal_entry": _entry_payload(s, str(already)),
            }
        reversal_id = reverse_ledger_entry(s, entry_id, p.id, reason)
        if reversal_id is None:
            raise ApiError("NOT_FOUND")
        # app_session runs with autoflush=False: flush the ORM-appended
        # reversal row before linking and reading it back.
        s.flush()
        _link_action(s, action_id, reversal_id)
        refresh_queued = refresh_public_snapshot_if_published(s, str(original["stage_id"]))
        audit_write(
            s,
            actor_id=p.id,
            actor_role=p.role,
            action="scoring.manual_reversal",
            entity_type="score_ledger_entry",
            entity_id=entry_id,
            request_id=request.state.request_id,
            details={
                "reversal_entry_id": reversal_id,
                "stage_id": str(original["stage_id"]),
                "original_reason_code": original["reason_code"],
                "reason": reason,
                "snapshot_refresh_queued": refresh_queued,
                "idempotency_key": idempotency_key,
            },
            event_scope=f"event:{event['id']}",
        )
        reversal = _entry_payload(s, reversal_id)
    return {
        "ok": True,
        "replayed": False,
        "already_reversed": False,
        "snapshot_refresh_queued": refresh_queued,
        "reversal_entry": reversal,
    }


# --- readable audit trail -----------------------------------------------------


@router.get("/admin/events/{event_id}/manual-scoring/audit")
def manual_scoring_audit(
    event_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    p: Principal = Depends(require_organizer),
):
    """Who scored what, when and why, read straight from the audit chain."""
    with app_session() as s:
        tid = require_tenant(s, p.tenant_id)
        event = require_event_in_tenant(s, event_id, tid)
        scope = f"event:{event['id']}"
        total = int(
            s.execute(
                text("SELECT count(*) FROM audit.entries WHERE event_scope = :scope AND action LIKE 'scoring.manual%'"),
                {"scope": scope},
            ).scalar_one()
        )
        rows = (
            s.execute(
                text(
                    "SELECT a.seq, a.ts, a.action, a.actor_id, u.email AS actor_email, a.entity_type, "
                    "a.entity_id, a.details FROM audit.entries a LEFT JOIN app.users u ON u.id = a.actor_id "
                    "WHERE a.event_scope = :scope AND a.action LIKE 'scoring.manual%' "
                    "ORDER BY a.seq DESC LIMIT :n OFFSET :o"
                ),
                {"scope": scope, "n": limit, "o": offset},
            )
            .mappings()
            .all()
        )
    return {
        "entries": [
            {
                "seq": int(r["seq"]),
                "ts": r["ts"],
                "action": r["action"],
                "actor_id": str(r["actor_id"]) if r["actor_id"] else None,
                "actor_email": r["actor_email"],
                "entity_type": r["entity_type"],
                "entity_id": r["entity_id"],
                "details": r["details"],
            }
            for r in rows
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }
