from __future__ import annotations

from fastapi.testclient import TestClient

from conftest import STAFF_PW, login, participant_client


def test_telemetry_is_silent_and_staff_can_investigate(client: TestClient):
    participant = participant_client(client, "p1.team1@example.com")
    response = participant.post(
        "/v1/malpractice/events",
        json={"type": "clipboard_paste", "detail": "Large paste", "metadata": {"length": 320}},
    )
    assert response.status_code == 200
    assert response.json() == {"ok": True}

    staff = TestClient(client.app)
    token = login(client, "organizer@example.com")["access_token"]
    staff.headers.update({"Authorization": f"Bearer {token}"})
    event_id = staff.get("/v1/admin/events").json()["events"][0]["id"]
    listed = staff.get(f"/v1/admin/events/{event_id}/incidents", params={"type": "clipboard_paste"})
    assert listed.status_code == 200, listed.text
    assert listed.json()["total"] == 1
    incident = listed.json()["incidents"][0]
    assert incident["severity"] == "medium"
    assert incident["participantName"]

    incident_id = incident["id"]
    assert staff.patch(f"/v1/admin/incidents/{incident_id}/status", json={"status": "under_review"}).status_code == 200
    assert staff.post(f"/v1/admin/incidents/{incident_id}/notes", json={"body": "Reviewed event context."}).status_code == 200
    detail = staff.get(f"/v1/admin/incidents/{incident_id}").json()
    assert {event["kind"] for event in detail["events"]} == {"telemetry_received", "status_change", "note_added"}
    assert detail["notes"][0]["body"] == "Reviewed event context."


def test_telemetry_requires_participant_auth(client: TestClient):
    response = client.post("/v1/malpractice/events", json={"type": "ctrl_c"})
    assert response.status_code == 401


def test_repeated_telemetry_coalesces_and_rate_limit_is_enforced(client: TestClient):
    participant = participant_client(client, "p1.team1@example.com")
    for _ in range(30):
        assert participant.post("/v1/malpractice/events", json={"type": "ctrl_c"}).status_code == 200
    limited = participant.post("/v1/malpractice/events", json={"type": "ctrl_c"})
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "AUTH_RATE_LIMITED"


def test_warning_and_confirmed_penalty_write_audited_ledger_entry(client: TestClient):
    participant = participant_client(client, "p1.team1@example.com")
    assert participant.post("/v1/malpractice/events", json={"type": "ctrl_shift_i"}).status_code == 200

    organizer = TestClient(client.app)
    organizer_token = login(client, "organizer@example.com")["access_token"]
    organizer.headers.update({"Authorization": f"Bearer {organizer_token}"})
    event_id = organizer.get("/v1/admin/events").json()["events"][0]["id"]
    incident = organizer.get(f"/v1/admin/events/{event_id}/incidents").json()["incidents"][0]
    incident_id = incident["id"]
    assert organizer.post(f"/v1/admin/incidents/{incident_id}/warning", json={"body": "Please stop this activity."}).status_code == 200
    organizer.patch(f"/v1/admin/incidents/{incident_id}/status", json={"status": "under_review"}).raise_for_status()
    organizer.patch(f"/v1/admin/incidents/{incident_id}/status", json={"status": "confirmed"}).raise_for_status()

    admin = TestClient(client.app)
    admin_token = login(client, "admin@example.com")["access_token"]
    admin.headers.update({"Authorization": f"Bearer {admin_token}"})
    no_step_up = admin.post(f"/v1/admin/incidents/{incident_id}/penalty", json={"amount": 10, "reason": "Confirmed misconduct", "confirm": True})
    assert no_step_up.status_code == 403
    assert no_step_up.json()["error"]["code"] == "ADMIN_STEP_UP_REQUIRED"
    admin.post("/v1/auth/step-up", json={"password": STAFF_PW}).raise_for_status()
    applied = admin.post(f"/v1/admin/incidents/{incident_id}/penalty", json={"amount": 10, "reason": "Confirmed misconduct", "confirm": True})
    assert applied.status_code == 200, applied.text
    assert applied.json() == {"ok": True, "penalty_points": -10.0, "status": "action_taken"}
    duplicate = admin.post(f"/v1/admin/incidents/{incident_id}/penalty", json={"amount": 10, "reason": "Confirmed misconduct", "confirm": True})
    assert duplicate.status_code == 409

    from sqlalchemy import text

    from app.db import app_session

    with app_session() as session:
        ledger = session.execute(
            text("SELECT points,category,incident_id FROM app.score_ledger_entries WHERE incident_id=CAST(:id AS uuid)"),
            {"id": incident_id},
        ).mappings().one()
    assert float(ledger["points"]) == -10.0
    assert ledger["category"] == "malpractice"
    assert str(ledger["incident_id"]) == incident_id
