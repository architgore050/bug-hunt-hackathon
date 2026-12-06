"""Projector / podium display (staff surface).

The venue projector is a dumb screen: the SERVER decides what it shows, from
the event schedule, never from the browser clock. Before the podium window the
projector shows the live team standings; from the podium time it shows only
the giant top-three podium. An organizer can override the mode manually from
the podium control page (audited, stored in the event config ``ceremony``
block).

Schedule source, in order:
1. ``ceremony.override`` (manual staff override: "podium" or "leaderboard");
2. ``ceremony.podium_at`` (explicit ISO timestamp, optional);
3. the latest ``ends_at`` among the event's level stages - the published
   schedule's last level window end (17:45 IST for the Fall Back event).

Podium display runs for ``ceremony.podium_minutes`` (default 15) but the
podium mode stays until an override or the end of the event.

This router is mounted on the STAFF app only: team totals are score-bearing
and must not leak through the participant origin before results are released.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import text

from ..audit import audit_write
from ..db import app_session, db_now
from ..deps import Principal, get_principal, require_organizer, require_staff
from ..errors import ApiError
from ..tenancy import require_event_in_tenant

router = APIRouter(tags=["projector"])

IST = timezone(timedelta(hours=5, minutes=30))
DEFAULT_PODIUM_MINUTES = 15


def _parse_when(raw) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        value = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=IST)


def _event(session, tenant_id: str) -> dict:
    row = (
        session.execute(
            text(
                "SELECT id, name, config FROM app.events WHERE tenant_id = CAST(:t AS uuid) "
                "ORDER BY created_at DESC LIMIT 1"
            ),
            {"t": tenant_id},
        )
        .mappings()
        .first()
    )
    if row is None:
        raise ApiError("NOT_FOUND", message="No event configured.")
    return dict(row)


def _team_totals(session, event_id: str) -> list[dict]:
    rows = (
        session.execute(
            text(
                "SELECT t.id, t.name, COALESCE(SUM(l.points), 0) AS points "
                "FROM app.teams t LEFT JOIN app.score_ledger_entries l "
                "ON l.team_id = t.id AND l.event_id = t.event_id "
                "WHERE t.event_id = CAST(:e AS uuid) "
                "GROUP BY t.id, t.name ORDER BY points DESC, t.name ASC, t.id"
            ),
            {"e": event_id},
        )
        .mappings()
        .all()
    )
    return [
        {"rank": i, "team_id": str(r["id"]), "team_name": r["name"], "score": round(float(r["points"]), 2)}
        for i, r in enumerate(rows, start=1)
    ]


def projector_state(session, event: dict, now: datetime) -> dict:
    """Resolve the projector mode from the server clock + schedule/override."""
    cfg = event.get("config") or {}
    ceremony = cfg.get("ceremony") if isinstance(cfg.get("ceremony"), dict) else {}
    override = ceremony.get("override")
    podium_at = _parse_when(ceremony.get("podium_at"))
    if podium_at is None:
        # The published schedule's last level window, honoring global time
        # adjustments exactly like the participant gate's effective deadline
        # (an organizer shift of a stage must move the podium too).
        podium_at = session.execute(
            text(
                "SELECT MAX(st.ends_at + make_interval(secs => COALESCE(adj.delta, 0))) "
                "FROM app.stages st "
                "LEFT JOIN LATERAL ("
                "  SELECT SUM(ta.delta_seconds) AS delta FROM app.time_adjustments ta "
                "  WHERE ta.stage_id = st.id AND ta.user_id IS NULL"
                ") adj ON TRUE "
                "WHERE st.event_id = CAST(:e AS uuid) AND st.kind = 'level' AND st.ends_at IS NOT NULL"
            ),
            {"e": str(event["id"])},
        ).scalar_one_or_none()
    mode = "podium" if podium_at is not None and now >= podium_at else "leaderboard"
    source = "schedule"
    if override in ("podium", "leaderboard"):
        mode = override
        source = "override"
    try:
        podium_minutes = int(ceremony.get("podium_minutes") or DEFAULT_PODIUM_MINUTES)
    except (TypeError, ValueError):
        podium_minutes = DEFAULT_PODIUM_MINUTES
    teams = _team_totals(session, str(event["id"]))
    return {
        "event_id": str(event["id"]),
        "event_name": event["name"],
        "server_time": now.isoformat(),
        "mode": mode,
        "source": source,
        "override": override if override in ("podium", "leaderboard") else None,
        "podium_at": podium_at.isoformat() if podium_at else None,
        "podium_ends_at": (podium_at + timedelta(minutes=podium_minutes)).isoformat() if podium_at else None,
        "teams": teams,
        "podium": teams[:3],
    }


@router.get("/projector")
def get_projector(p: Principal = Depends(get_principal)):
    """Current projector payload (staff only: it carries team totals)."""
    require_staff()(p)
    with app_session() as s:
        event = _event(s, p.tenant_id)
        return projector_state(s, event, db_now(s))


class ProjectorOverrideIn(BaseModel):
    mode: Literal["auto", "podium", "leaderboard"]
    reason: str = Field(min_length=3, max_length=500)


@router.post("/admin/events/{event_id}/projector-override")
def set_projector_override(
    event_id: str,
    body: ProjectorOverrideIn,
    request: Request,
    p: Principal = Depends(require_organizer),
):
    """Manual projector override for staff (audited; 'auto' returns to the schedule)."""
    with app_session() as s:
        require_event_in_tenant(s, event_id, p.tenant_id)
        row = (
            s.execute(
                text("SELECT id, name, config FROM app.events WHERE id = CAST(:e AS uuid) FOR UPDATE"),
                {"e": event_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            raise ApiError("NOT_FOUND")
        cfg = dict(row["config"] or {})
        ceremony = dict(cfg.get("ceremony") or {}) if isinstance(cfg.get("ceremony"), dict) else {}
        ceremony["override"] = None if body.mode == "auto" else body.mode
        ceremony["override_reason"] = body.reason.strip()
        ceremony["override_at"] = db_now(s).isoformat()
        cfg["ceremony"] = ceremony
        s.execute(
            text(
                "UPDATE app.events SET config = CAST(:c AS jsonb), config_version = config_version + 1 "
                "WHERE id = CAST(:e AS uuid)"
            ),
            {"c": __import__("json").dumps(cfg), "e": event_id},
        )
        audit_write(
            s,
            actor_id=p.id,
            actor_role=p.role,
            action="event.projector_override",
            entity_type="event",
            entity_id=event_id,
            request_id=request.state.request_id,
            details={"mode": body.mode, "reason": body.reason.strip()},
            event_scope=f"event:{event_id}",
        )
        event = {"id": row["id"], "name": row["name"], "config": cfg}
        return projector_state(s, event, db_now(s))
