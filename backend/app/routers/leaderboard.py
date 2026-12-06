"""Leaderboard and results (spec LBD-01/RES-01).

Participant visibility is gated by publication completion by default: nothing
is shown until the stage is released/final with a non-null
results_published_at marker. The configured modes (hidden | frozen with
delayed snapshots | live) shape what is visible after publication.

Owner decision (Fall Back): the event config may set
``leaderboard.always_visible`` to keep standings open for every round. In that
mode the endpoint returns the latest snapshot, or LIVE standings computed from
the append-only score ledger when no fresh snapshot exists. Only rank, team
name and total are exposed; verdicts, matched bug codes and per-submission
feedback stay gated by the release markers. Participants never see other
participants' reports or per-bug detail.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import text

from .. import copy_paste, leaderboard_config
from ..db import app_session
from ..deps import Principal, get_principal, require_role, require_staff
from ..errors import ApiError
from ..scoring import live_standings
from ..tenancy import require_stage_in_tenant

router = APIRouter(tags=["leaderboard"])


def _snapshot_is_stale(s, stage_id: str, snapshot_created_at: datetime) -> bool:
    """True when score-bearing stage state moved after the snapshot.

    The ledger is the standings source and stage transitions cover status
    changes (for example a reopened stage), so a snapshot older than either
    one is not the latest word. Both subqueries are indexed by stage_id and
    the whole check is one round trip.
    """
    latest = s.execute(
        text(
            "SELECT GREATEST("
            "COALESCE((SELECT MAX(created_at) FROM app.score_ledger_entries "
            "WHERE stage_id = CAST(:s AS uuid)), 'epoch'::timestamptz), "
            "COALESCE((SELECT MAX(created_at) FROM app.stage_transitions "
            "WHERE stage_id = CAST(:s AS uuid)), 'epoch'::timestamptz))"
        ),
        {"s": stage_id},
    ).scalar_one()
    return latest is not None and snapshot_created_at < latest


def _stage_feedback_released(s, stage_id: str) -> bool:
    """REM-009: authoritative per-stage feedback release state.

    The stage publication marker (``results_published_at``, written by the
    release_feedback publish transaction) is the authoritative stage-wide
    signal: results are out exactly when it is set. The legacy
    per-submission ``feedback_released`` flag alone never exposes results
    (ADR-021) and never covers stages with zero classic submissions (level
    stages have no ``app.submissions`` rows), so the marker is the gate.
    """
    return bool(
        s.execute(
            text("SELECT results_published_at IS NOT NULL FROM app.stages WHERE id = CAST(:s AS uuid)"),
            {"s": stage_id},
        ).scalar()
    )


@router.get("/leaderboard/{stage_id}")
def leaderboard(
    stage_id: str,
    request: Request,
    response: Response,
    since: int | None = Query(default=None, ge=0),
    p: Principal = Depends(get_principal),
):
    is_participant = p.role == "participant"
    if not is_participant:
        require_staff()(p)
    with app_session() as s:
        # REM-001: tenant-scoped stage lookup; a foreign/missing stage is a
        # non-enumerating 404 instead of a cross-tenant read.
        stage = require_stage_in_tenant(s, stage_id, p.tenant_id)
        # Owner decision: the event config can keep the board open for every
        # round. Server-owned config, read once per request.
        event_cfg = s.execute(
            text("SELECT config FROM app.events WHERE id = CAST(:e AS uuid)"),
            {"e": str(stage["event_id"])},
        ).scalar_one()
        always = leaderboard_config.always_visible(event_cfg)
        # A published board is still event-private. A participant must
        # belong to a team in this exact event and tenant before any snapshot
        # is read. UUID secrecy is not authorization.
        if is_participant:
            membership = s.execute(
                text(
                    "SELECT 1 FROM app.team_members tm "
                    "JOIN app.teams t ON t.id = tm.team_id "
                    "JOIN app.events e ON e.id = t.event_id "
                    "JOIN app.users u ON u.id = tm.user_id "
                    "WHERE tm.user_id = CAST(:u AS uuid) "
                    "AND t.event_id = CAST(:e AS uuid) AND e.tenant_id = u.tenant_id "
                    "LIMIT 1"
                ),
                {"u": p.id, "e": str(stage["event_id"])},
            ).first()
            if membership is None:
                raise ApiError("NOT_FOUND")
            # Publication completion, not a configurable live/frozen mode,
            # controls when participant score data can be read. The event
            # always_visible flag is the owner's explicit override: standings
            # stay open, verdicts and feedback do not.
            if not always and (
                stage["status"] not in ("released", "final") or stage["results_published_at"] is None
            ):
                return {"visible": False, "message": "Results have not been released yet."}
        cfg = stage["config"] or {}
        mode = cfg.get("leaderboard_mode", "hidden")
        delay_s = int(cfg.get("leaderboard_delay_s", 600))
        cutoff = datetime.now(UTC) - timedelta(seconds=delay_s if mode == "frozen" else 0)
        query = (
            "SELECT version, payload, created_at FROM app.leaderboard_snapshots "
            "WHERE stage_id = CAST(:s AS uuid) AND created_at <= :cutoff"
        )
        if is_participant:
            query += " AND visibility = 'public'"
        query += (
            " AND (CAST(:published_at AS timestamptz) IS NULL "
            "OR created_at >= CAST(:published_at AS timestamptz)) "
            "ORDER BY version DESC LIMIT 1"
        )
        snap = (
            s.execute(
                text(query),
                {"s": stage_id, "cutoff": cutoff, "published_at": stage["results_published_at"]},
            )
            .mappings()
            .first()
        )
        # Always-visible board: the page and the projector must never depend
        # on a snapshot existing (or being current). When the snapshot is
        # missing or predates the latest ledger/transition, compute live
        # standings from the append-only ledger - rank, team name and total
        # only, never verdicts or component detail.
        if is_participant and always and (snap is None or _snapshot_is_stale(s, stage_id, snap["created_at"])):
            board = live_standings(s, event_id=str(stage["event_id"]), stage_id=stage_id)
            return {
                "visible": True,
                "live": True,
                "snapshot": board,
                "generated_at": board["generated_at"],
                "message": "Live standings from the score ledger.",
            }
    if snap is None:
        return {"visible": True, "snapshot": None, "message": "No results published yet."}
    # REM-055: conditional polling. The ETag is derived from the snapshot
    # version (the deterministic sequence written by save_snapshot), so an
    # unchanged snapshot short-circuits to 304 with an empty body and the
    # client keeps its cached payload instead of re-downloading it.
    etag = f'W/"lb-{stage_id}-{snap["version"]}"'
    if request.headers.get("If-None-Match") == etag:
        return Response(status_code=304, headers={"ETag": etag})
    # Version-based conditional polling (from main): a client that already has
    # snapshot version >= the current one gets an empty 304. The two mechanisms
    # (ETag via If-None-Match, explicit ?since= version) are complementary: a
    # client that does not cache the payload still gets cheap polling.
    if since is not None and int(snap["version"]) <= since:
        return Response(status_code=304, headers={"ETag": etag})
    response.headers["ETag"] = etag
    return {
        "visible": True,
        "version": snap["version"],
        "snapshot": snap["payload"],
        "generated_at": snap["created_at"].isoformat(),
    }


@router.get("/results/{stage_id}")
def my_results(stage_id: str, p: Principal = Depends(get_principal)):
    require_role("participant")(p)
    with app_session() as s:
        # REM-001: tenant-scoped stage lookup before any result read.
        stage = require_stage_in_tenant(s, stage_id, p.tenant_id)
        # Resolve membership inside this stage's event. A user's membership in
        # a different event must never authorize access to this event's score,
        # and a non-member must NOT learn whether the stage exists at all
        # (return 404 before any release-state signal leaks via RELEASE_BLOCKED).
        team = s.execute(
            text(
                "SELECT tm.team_id FROM app.team_members tm "
                "JOIN app.teams t ON t.id = tm.team_id "
                "JOIN app.events e ON e.id = t.event_id "
                "JOIN app.users u ON u.id = tm.user_id "
                "WHERE tm.user_id = CAST(:u AS uuid) AND t.event_id = CAST(:e AS uuid) "
                "AND e.tenant_id = u.tenant_id "
                "ORDER BY tm.joined_at DESC LIMIT 1"
            ),
            {"u": p.id, "e": str(stage["event_id"])},
        ).first()
        if team is None:
            raise ApiError("NOT_FOUND")
        # REM-009: results are score-bearing. Before the stage's feedback is
        # released they must not be served at all: a 200 with released:false
        # is a soft gate the client may ignore, so raise RELEASE_BLOCKED.
        # (Checked AFTER team membership so non-members get a uniform 404
        # and do not learn the stage's release state.)
        if not _stage_feedback_released(s, stage_id):
            # MANUAL-REVALIDATION (REM-062): terminal-state/time semantics need contract tests.
            raise ApiError("RELEASE_BLOCKED", details={"reason": "Feedback not released for this stage."})

        released = stage["status"] in ("released", "final") and stage["results_published_at"] is not None
        if not released:
            return {"released": False, "message": "Results are not released yet."}

        # Per-level copy/paste opt-in is server-owned; expose the runtime
        # penalty percent so the lower award points in the ledger are
        # explained instead of looking like an unexplained deduction.
        copy_paste_penalty_percent = (
            copy_paste.penalty_percent(s) if copy_paste.is_opted_in(s, stage_id=stage_id, team_id=str(team[0])) else 0.0
        )
        rows = (
            s.execute(
                text(
                    "SELECT l.component, l.kind, l.points, l.reason_code, s.title, s.receipt_code, "
                    "s.matched_bug_code, s.received_at "
                    "FROM app.score_ledger_entries l "
                    "LEFT JOIN app.submissions s ON s.id = l.submission_id "
                    "WHERE l.stage_id = CAST(:st AS uuid) AND l.event_id = CAST(:e AS uuid) "
                    "AND l.team_id = CAST(:t AS uuid) ORDER BY l.created_at, l.id"
                ),
                {"st": stage_id, "e": str(stage["event_id"]), "t": str(team[0])},
            )
            .mappings()
            .all()
        )
        # REM-010: single-pass ledger total. Every row (including penalties)
        # contributes to ``total`` exactly once; penalty rows are reported as
        # a separate informational subtotal and are excluded from
        # by_component so components + penalties always reconcile to total.
        by_component: dict[str, float] = {}
        penalties = 0.0
        bonuses = 0.0
        total = 0.0
        items = []
        for r in rows:
            pts = float(r["points"])
            total += pts
            if r["kind"] == "penalty":
                penalties += pts
            else:
                if r["component"] == "ctf_bonus":
                    bonuses += pts
                by_component[r["component"]] = by_component.get(r["component"], 0.0) + pts
            items.append(
                {
                    "component": r["component"],
                    "kind": r["kind"],
                    "points": pts,
                    "reason_code": r["reason_code"],
                    "title": r["title"],
                    "receipt_code": r["receipt_code"],
                    "matched_bug_code": r["matched_bug_code"],
                    "received_at": r["received_at"].isoformat() if r["received_at"] else None,
                }
            )
        # REM-049: own-team rank among released stage totals (count of teams
        # with a strictly higher ledger total in the same stage, +1). All the
        # stage's teams count, including teams without ledger rows (their
        # total is 0), so a penalized team ranks below every zero-score team.
        # The per-team total is a correlated subquery on app.teams: joining
        # team_members to the ledger would fan out each ledger row once per
        # member and multiply every team total by its member count.
        rank = (
            s.execute(
                text(
                    "SELECT COUNT(*) FROM ("
                    "SELECT t.id FROM app.teams t "
                    "WHERE t.event_id = (SELECT event_id FROM app.stages WHERE id = CAST(:st AS uuid)) "
                    "AND COALESCE((SELECT SUM(l.points) FROM app.score_ledger_entries l "
                    "WHERE l.team_id = t.id AND l.stage_id = CAST(:st AS uuid)), 0) > :total"
                    ") AS higher"
                ),
                {"st": stage_id, "total": total},
            ).scalar_one()
        ) + 1
    return {
        "released": True,
        "total": round(total, 2),
        "by_component": {k: round(v, 2) for k, v in by_component.items()},
        "penalties": round(penalties, 2),
        "bonuses": round(bonuses, 2),
        "copy_paste_penalty_percent": round(copy_paste_penalty_percent, 2),
        "rank": int(rank),
        "entries": items,
    }
