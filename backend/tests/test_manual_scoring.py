"""Manual scoring backup: mode switch, manual award, reversal, caps, step-up,
tenant isolation and idempotency.

The feature exists for event day: if the automated pipeline misbehaves, an
organizer switches the event to manual scoring and scores submissions by hand.
Every write must stay append-only, capped and auditable.
"""

from __future__ import annotations

import hashlib
import uuid

from conftest import STAFF_PW, login, worker_drain
from fastapi.testclient import TestClient
from sqlalchemy import text


def _staff(client: TestClient, email: str = "organizer@example.com", *, step_up: bool = False) -> TestClient:
    token = login(client, email)["access_token"]
    staff = TestClient(client.app)
    staff.headers.update({"Authorization": f"Bearer {token}"})
    if step_up:
        response = staff.post("/v1/auth/step-up", json={"password": STAFF_PW})
        assert response.status_code == 200, response.text
    return staff


def _context(stage_kind: str = "main", ordinal: int = 1) -> dict:
    from app.db import app_session

    with app_session() as session:
        row = (
            session.execute(
                text(
                    "SELECT e.id AS event_id, e.tenant_id, st.id AS stage_id, st.config AS stage_config, "
                    "t.id AS team_id, tm.user_id, "
                    "(SELECT cv.id FROM app.challenge_versions cv WHERE cv.event_id = e.id "
                    " ORDER BY cv.created_at, cv.id LIMIT 1) AS challenge_id FROM app.events e "
                    "JOIN app.stages st ON st.event_id = e.id AND st.kind = :kind AND st.ordinal = :ord "
                    "JOIN app.teams t ON t.event_id = e.id "
                    "JOIN app.team_members tm ON tm.team_id = t.id "
                    "ORDER BY e.created_at, t.name, tm.joined_at, tm.user_id LIMIT 1"
                ),
                {"kind": stage_kind, "ord": ordinal},
            )
            .mappings()
            .one()
        )
    return dict(row)


def _activate_stage(stage_id: str, *, max_points: float | None = None, published: bool = False) -> None:
    from app.db import app_session

    with app_session() as session:
        if max_points is not None:
            session.execute(
                text(
                    "UPDATE app.stages SET status = 'active', config = config || CAST(:patch AS jsonb) "
                    "WHERE id = CAST(:s AS uuid)"
                ),
                {"s": stage_id, "patch": f'{{"max_points": {max_points}}}'},
            )
        else:
            session.execute(
                text("UPDATE app.stages SET status = 'active' WHERE id = CAST(:s AS uuid)"), {"s": stage_id}
            )
        if published:
            session.execute(
                text(
                    "UPDATE app.stages SET status = 'released', results_published_at = now() WHERE id = CAST(:s AS uuid)"
                ),
                {"s": stage_id},
            )


def _set_mode_manual(staff: TestClient, event_id: str) -> None:
    response = staff.post(
        f"/v1/admin/events/{event_id}/scoring-mode",
        json={"mode": "manual", "reason": "Event-day backup: take over scoring"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["scoring_mode"] == "manual"


def _insert_submission(session, context: dict, *, kind: str = "bug_report", status: str = "needs_review") -> str:
    from app.db import uuid7

    submission_id = str(uuid7())
    session.execute(
        text(
            "INSERT INTO app.submissions (id, tenant_id, event_id, stage_id, challenge_version_id, team_id, author_id, "
            "kind, idempotency_key, payload, payload_hash, status, receipt_code, title, file_path, line_start, line_end, "
            "feedback_released, received_at) VALUES (CAST(:id AS uuid), CAST(:tenant AS uuid), CAST(:event AS uuid), "
            "CAST(:stage AS uuid), CAST(:challenge AS uuid), CAST(:team AS uuid), CAST(:user AS uuid), :kind, "
            ":key, '{}', :hash, :status, :receipt, :title, 'db.js', 1, 2, true, clock_timestamp())"
        ),
        {
            "id": submission_id,
            "tenant": str(context["tenant_id"]),
            "event": str(context["event_id"]),
            "stage": str(context["stage_id"]),
            "challenge": str(context["challenge_id"]),
            "team": str(context["team_id"]),
            "user": str(context["user_id"]),
            "kind": kind,
            "key": f"manual-scoring-{submission_id}",
            "hash": hashlib.sha256(b"{}").hexdigest(),
            "status": status,
            "receipt": f"MSC-{submission_id[:8]}",
            "title": f"Manual scoring {submission_id[:8]}",
        },
    )
    return submission_id


def _entry_body(submission_id: str, **overrides) -> dict:
    body = {
        "submission_id": submission_id,
        "award_unit_id": "BUG-1",
        "component": "functional_test",
        "kind": "award",
        "points": 5.0,
        "reason": "Manual award after pipeline failure",
        "override": False,
    }
    body.update(overrides)
    return body


def _post_entry(staff: TestClient, event_id: str, body: dict, key: str | None = None):
    return staff.post(
        f"/v1/admin/events/{event_id}/manual-scoring/entries",
        json=body,
        headers={"Idempotency-Key": key or f"manual-{uuid.uuid4()}"},
    )


def _reverse(staff: TestClient, event_id: str, entry_id: str, key: str | None = None):
    return staff.post(
        f"/v1/admin/events/{event_id}/manual-scoring/entries/{entry_id}/reverse",
        json={"reason": "Reversal after organizer review"},
        headers={"Idempotency-Key": key or f"reverse-{uuid.uuid4()}"},
    )


def test_scoring_mode_switch_is_step_up_protected_audited_and_idempotent(client):
    organizer = _staff(client, step_up=True)
    no_step_up = _staff(client)
    context = _context()
    event_id = str(context["event_id"])

    current = organizer.get(f"/v1/admin/events/{event_id}/scoring-mode")
    assert current.status_code == 200, current.text
    assert current.json()["scoring_mode"] == "automated"

    denied = no_step_up.post(
        f"/v1/admin/events/{event_id}/scoring-mode",
        json={"mode": "manual", "reason": "Take over scoring"},
    )
    assert denied.status_code == 403, denied.text
    assert denied.json()["error"]["code"] == "ADMIN_STEP_UP_REQUIRED"

    changed = organizer.post(
        f"/v1/admin/events/{event_id}/scoring-mode",
        json={"mode": "manual", "reason": "Take over scoring"},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["changed"] is True

    replay = organizer.post(
        f"/v1/admin/events/{event_id}/scoring-mode",
        json={"mode": "manual", "reason": "Take over scoring"},
    )
    assert replay.status_code == 200, replay.text
    assert replay.json()["changed"] is False

    invalid = organizer.post(
        f"/v1/admin/events/{event_id}/scoring-mode",
        json={"mode": "sideways", "reason": "Invalid mode"},
    )
    assert invalid.status_code == 422, invalid.text

    from app.db import app_session

    with app_session() as session:
        mode = session.execute(
            text("SELECT scoring_mode FROM app.events WHERE id = CAST(:e AS uuid)"), {"e": event_id}
        ).scalar_one()
        audits = (
            session.execute(
                text(
                    "SELECT details FROM audit.entries WHERE action = 'event.scoring_mode_changed' "
                    "AND event_scope = :scope"
                ),
                {"scope": f"event:{event_id}"},
            )
            .mappings()
            .all()
        )
    assert mode == "manual"
    assert len(audits) == 1
    assert audits[0]["details"]["from"] == "automated" and audits[0]["details"]["to"] == "manual"
    assert audits[0]["details"]["reason"] == "Take over scoring"


def test_manual_mode_routes_report_to_human_review_without_scoring(client):
    from app.db import app_session
    from app.evaluator import evaluate_submission

    organizer = _staff(client, step_up=True)
    context = _context()
    event_id = str(context["event_id"])
    _activate_stage(str(context["stage_id"]))
    _set_mode_manual(organizer, event_id)
    with app_session() as session:
        submission_id = _insert_submission(session, context, status="received")
        session.execute(
            text("UPDATE app.submissions SET evaluation_state = 'RECEIVED' WHERE id = CAST(:s AS uuid)"),
            {"s": submission_id},
        )

    evaluate_submission({"submission_id": submission_id})
    assert worker_drain(5) >= 1

    with app_session() as session:
        row = (
            session.execute(
                text(
                    "SELECT status, evaluation_state, matched_bug_code FROM app.submissions WHERE id = CAST(:s AS uuid)"
                ),
                {"s": submission_id},
            )
            .mappings()
            .one()
        )
        item = (
            session.execute(
                text("SELECT status, reason FROM app.review_items WHERE submission_id = CAST(:s AS uuid)"),
                {"s": submission_id},
            )
            .mappings()
            .one()
        )
        ledger = session.execute(
            text("SELECT count(*) FROM app.score_ledger_entries WHERE submission_id = CAST(:s AS uuid)"),
            {"s": submission_id},
        ).scalar_one()
        claims = session.execute(
            text("SELECT count(*) FROM app.award_claims WHERE submission_id = CAST(:s AS uuid)"),
            {"s": submission_id},
        ).scalar_one()
    assert row["status"] == "needs_review"
    assert row["evaluation_state"] == "NEEDS_REVIEW"
    assert row["matched_bug_code"] is None
    assert item["status"] == "open" and item["reason"] == "manual_scoring"
    assert int(ledger) == 0 and int(claims) == 0


def test_manual_award_is_append_only_audited_idempotent_and_reversible(client):
    from app.db import app_session

    organizer = _staff(client, step_up=True)
    context = _context()
    event_id = str(context["event_id"])
    _activate_stage(str(context["stage_id"]))
    _set_mode_manual(organizer, event_id)
    with app_session() as session:
        submission_id = _insert_submission(session, context)

    body = _entry_body(submission_id)
    key = f"award-{uuid.uuid4()}"
    first = _post_entry(organizer, event_id, body, key)
    assert first.status_code == 200, first.text
    entry = first.json()["entry"]
    assert entry["kind"] == "award" and entry["component"] == "functional_test"
    assert entry["points"] == 5.0 and entry["reason_code"] == "MANUAL_AWARD"
    assert entry["actor_id"] == organizer.get("/v1/me").json()["id"]

    replay = _post_entry(organizer, event_id, body, key)
    assert replay.status_code == 200, replay.text
    assert replay.json()["replayed"] is True
    assert replay.json()["entry"]["id"] == entry["id"]

    conflict = _post_entry(organizer, event_id, {**body, "points": 6.0}, key)
    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"

    duplicate = _post_entry(organizer, event_id, body, f"award-{uuid.uuid4()}")
    assert duplicate.status_code == 409, duplicate.text
    assert duplicate.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"

    with app_session() as session:
        ledger_count = session.execute(
            text("SELECT count(*) FROM app.score_ledger_entries WHERE submission_id = CAST(:s AS uuid)"),
            {"s": submission_id},
        ).scalar_one()
        audit = (
            session.execute(
                text(
                    "SELECT actor_id, details FROM audit.entries WHERE action = 'scoring.manual_award' "
                    "AND entity_id = :entry"
                ),
                {"entry": entry["id"]},
            )
            .mappings()
            .one()
        )
    assert int(ledger_count) == 1
    assert str(audit["actor_id"]) == entry["actor_id"]
    assert audit["details"]["reason"] == "Manual award after pipeline failure"
    assert audit["details"]["ledger_entry_id"] == entry["id"]

    reverse_key = f"reverse-{uuid.uuid4()}"
    reversed_response = _reverse(organizer, event_id, entry["id"], reverse_key)
    assert reversed_response.status_code == 200, reversed_response.text
    reversal = reversed_response.json()["reversal_entry"]
    assert reversal["kind"] == "reversal" and reversal["points"] == -5.0
    assert reversal["reverses_entry_id"] == entry["id"]

    replay_reverse = _reverse(organizer, event_id, entry["id"], reverse_key)
    assert replay_reverse.status_code == 200, replay_reverse.text
    assert replay_reverse.json()["replayed"] is True
    assert replay_reverse.json()["reversal_entry"]["id"] == reversal["id"]

    already = _reverse(organizer, event_id, entry["id"])
    assert already.status_code == 200, already.text
    assert already.json()["already_reversed"] is True

    reverse_of_reversal = _reverse(organizer, event_id, reversal["id"])
    assert reverse_of_reversal.status_code == 422, reverse_of_reversal.text

    with app_session() as session:
        rows = (
            session.execute(
                text(
                    "SELECT kind, points, reverses_entry_id FROM app.score_ledger_entries "
                    "WHERE submission_id = CAST(:s AS uuid) ORDER BY created_at, id"
                ),
                {"s": submission_id},
            )
            .mappings()
            .all()
        )
    assert len(rows) == 2
    assert float(sum(row["points"] for row in rows)) == 0.0
    assert sorted(row["kind"] for row in rows) == ["award", "reversal"]


def test_manual_entry_caps_require_explicit_override(client):
    from app.db import app_session

    organizer = _staff(client, step_up=True)
    context = _context()
    event_id = str(context["event_id"])
    _activate_stage(str(context["stage_id"]), max_points=10)
    _set_mode_manual(organizer, event_id)
    with app_session() as session:
        submission_id = _insert_submission(session, context)

    ok = _post_entry(
        organizer,
        event_id,
        _entry_body(submission_id, kind="adjustment", component="adjustment", award_unit_id=None, points=8.0),
    )
    assert ok.status_code == 200, ok.text

    over_stage = _post_entry(
        organizer,
        event_id,
        _entry_body(submission_id, kind="adjustment", component="adjustment", award_unit_id=None, points=5.0),
    )
    assert over_stage.status_code == 422, over_stage.text
    assert over_stage.json()["error"]["details"]["cap"]["cap"] == "stage"
    assert over_stage.json()["error"]["details"]["cap"]["max"] == 10

    short_override = _post_entry(
        organizer,
        event_id,
        _entry_body(
            submission_id,
            kind="adjustment",
            component="adjustment",
            award_unit_id=None,
            points=5.0,
            override=True,
            reason="short",
        ),
    )
    assert short_override.status_code == 422, short_override.text

    override = _post_entry(
        organizer,
        event_id,
        _entry_body(
            submission_id,
            kind="adjustment",
            component="adjustment",
            award_unit_id=None,
            points=5.0,
            override=True,
            reason="Stage ceiling must be exceeded to restore the missing award",
        ),
    )
    assert override.status_code == 200, override.text
    assert override.json()["override_applied"] is True
    assert override.json()["entry"]["note"].startswith("[OVERRIDE]")

    penalty_over = _post_entry(
        organizer,
        event_id,
        _entry_body(submission_id, kind="penalty", component="penalty", award_unit_id=None, points=-3.0),
    )
    assert penalty_over.status_code == 422, penalty_over.text
    assert penalty_over.json()["error"]["details"]["cap"]["cap"] == "penalty"

    penalty_ok = _post_entry(
        organizer,
        event_id,
        _entry_body(submission_id, kind="penalty", component="penalty", award_unit_id=None, points=-2.0),
    )
    assert penalty_ok.status_code == 200, penalty_ok.text


def test_manual_award_unit_cap_uses_frozen_repair_ticket_points(client):
    from app.db import app_session

    organizer = _staff(client, step_up=True)
    context = _context(stage_kind="level", ordinal=3)
    event_id = str(context["event_id"])
    tickets = (context["stage_config"] or {}).get("repair_tickets") or {}
    assert tickets
    ticket, base = sorted(tickets.items())[0]
    base = float(base)
    _activate_stage(str(context["stage_id"]))
    _set_mode_manual(organizer, event_id)
    with app_session() as session:
        submission_id = _insert_submission(session, context, kind="level_artifact")

    over_unit = _post_entry(
        organizer,
        event_id,
        _entry_body(submission_id, award_unit_id=ticket, points=base + 1, component="functional_test"),
    )
    assert over_unit.status_code == 422, over_unit.text
    assert over_unit.json()["error"]["details"]["cap"]["cap"] == "unit"
    assert over_unit.json()["error"]["details"]["cap"]["max"] == base

    exact = _post_entry(
        organizer,
        event_id,
        _entry_body(submission_id, award_unit_id=ticket, points=base, component="functional_test"),
    )
    assert exact.status_code == 200, exact.text

    override = _post_entry(
        organizer,
        event_id,
        _entry_body(
            submission_id,
            award_unit_id=ticket,
            points=base + 1,
            component="code_review",
            override=True,
            reason="Frozen ticket points understate the accepted evidence",
        ),
    )
    assert override.status_code == 200, override.text
    assert override.json()["override_applied"] is True


def test_manual_scoring_requires_manual_mode_active_stage_and_step_up(client):
    from app.db import app_session

    organizer = _staff(client, step_up=True)
    context = _context()
    event_id = str(context["event_id"])
    with app_session() as session:
        submission_id = _insert_submission(session, context)

    # automated mode is refused before anything is scored
    automated = _post_entry(organizer, event_id, _entry_body(submission_id))
    assert automated.status_code == 422, automated.text
    assert "scoring_mode" in automated.json()["error"]["details"]

    _set_mode_manual(organizer, event_id)
    # manual mode, but the stage has not started
    not_active = _post_entry(organizer, event_id, _entry_body(submission_id))
    assert not_active.status_code == 422, not_active.text
    assert "stage" in not_active.json()["error"]["details"]

    _activate_stage(str(context["stage_id"]))
    no_step_up = _staff(client)
    denied = _post_entry(no_step_up, event_id, _entry_body(submission_id))
    assert denied.status_code == 403, denied.text
    assert denied.json()["error"]["code"] == "ADMIN_STEP_UP_REQUIRED"


def test_manual_scoring_is_tenant_and_event_scoped(client):
    from app.db import app_session, uuid7

    organizer = _staff(client, step_up=True)
    context = _context()
    event_id = str(context["event_id"])
    _activate_stage(str(context["stage_id"]))
    _set_mode_manual(organizer, event_id)

    foreign_event = str(uuid7())
    foreign_tenant = str(uuid7())
    with app_session() as session:
        session.execute(
            text("INSERT INTO app.tenants (id, name, slug) VALUES (CAST(:t AS uuid), 'Foreign tenant', :slug)"),
            {"t": foreign_tenant, "slug": f"foreign-{foreign_tenant[:8]}"},
        )
        session.execute(
            text(
                "INSERT INTO app.events (id, tenant_id, slug, name, status, timezone, duration_minutes, "
                "max_participants, max_teams, rules_version) VALUES (CAST(:e AS uuid), CAST(:t AS uuid), :slug, "
                "'Foreign event', 'configured', 'Asia/Kolkata', 180, 10, 5, 1)"
            ),
            {"e": foreign_event, "t": foreign_tenant, "slug": f"foreign-event-{foreign_event[:8]}"},
        )
        submission_id = _insert_submission(session, context)

    denied = organizer.get(f"/v1/admin/events/{foreign_event}/scoring-mode")
    assert denied.status_code == 404, denied.text
    denied_entry = _post_entry(organizer, foreign_event, _entry_body(submission_id))
    assert denied_entry.status_code == 404, denied_entry.text

    # A submission from this event is not found under the foreign event id.
    cross = organizer.get(f"/v1/admin/events/{foreign_event}/manual-scoring/submissions/{submission_id}")
    assert cross.status_code == 404, cross.text


def test_new_scores_stop_at_publication_but_reversals_are_the_correction_path(client):
    from app.db import app_session

    organizer = _staff(client, step_up=True)
    context = _context()
    event_id = str(context["event_id"])
    _activate_stage(str(context["stage_id"]))
    _set_mode_manual(organizer, event_id)
    with app_session() as session:
        submission_id = _insert_submission(session, context)

    first = _post_entry(organizer, event_id, _entry_body(submission_id))
    assert first.status_code == 200, first.text
    entry_id = first.json()["entry"]["id"]

    _activate_stage(str(context["stage_id"]), published=True)

    blocked = _post_entry(organizer, event_id, _entry_body(submission_id, component="code_review"))
    assert blocked.status_code == 422, blocked.text
    assert "published" in blocked.json()["error"]["details"]["stage"].lower()

    reversal = _reverse(organizer, event_id, entry_id)
    assert reversal.status_code == 200, reversal.text
    assert reversal.json()["snapshot_refresh_queued"] is True

    with app_session() as session:
        jobs = session.execute(
            text(
                "SELECT count(*) FROM app.jobs WHERE kind = 'refresh_leaderboard' "
                "AND payload ->> 'stage_id' = :stage AND payload ->> 'visibility' = 'public'"
            ),
            {"stage": str(context["stage_id"])},
        ).scalar_one()
    assert int(jobs) == 1
