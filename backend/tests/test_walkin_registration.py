"""Walk-in registration open to any staff role (admin/organizer/reviewer)."""

from __future__ import annotations

import uuid

from conftest import STAFF_PW, login
from fastapi.testclient import TestClient


def _staff(client: TestClient, email: str, *, step_up: bool = False) -> TestClient:
    token = login(client, email)["access_token"]
    s = TestClient(client.app)
    s.headers.update({"Authorization": f"Bearer {token}"})
    if step_up:
        assert s.post("/v1/auth/step-up", json={"password": STAFF_PW}).status_code == 200
    return s


def _event_with_team(staff: TestClient) -> tuple[str, str]:
    slug = f"walkin-{uuid.uuid4().hex[:12]}"
    r = staff.post(
        "/v1/admin/events",
        json={"name": "Walk-in Event", "slug": slug, "duration_minutes": 90, "max_participants": 20, "max_teams": 4},
    )
    assert r.status_code == 201, r.text
    event_id = r.json()["event_id"]
    t = staff.post(f"/v1/admin/events/{event_id}/teams", json={"name": "Walk-in Team"})
    assert t.status_code == 201, t.text
    return event_id, t.json()["team_id"]


def _register(staff: TestClient, event_id: str, team_id: str, email: str):
    return staff.post(
        f"/v1/admin/events/{event_id}/participants",
        json={"email": email, "name": "Walk In", "team_id": team_id},
    )


def test_organizer_can_register_walkin_with_step_up(client: TestClient, staff_identity_app_session):
    organizer = _staff(client, "organizer@example.com", step_up=True)
    event_id, team_id = _event_with_team(organizer)
    r = _register(organizer, event_id, team_id, f"org-{uuid.uuid4().hex[:6]}@example.com")
    assert r.status_code == 201, r.text


def test_reviewer_can_register_walkin_with_step_up(client: TestClient, staff_identity_app_session):
    # Any staff role: a reviewer may take a last-minute registration. A reviewer
    # cannot create events/teams, so an organizer sets up the event + team.
    organizer = _staff(client, "organizer@example.com", step_up=True)
    event_id, team_id = _event_with_team(organizer)
    reviewer = _staff(client, "reviewer1@example.com", step_up=True)
    r = _register(reviewer, event_id, team_id, f"rev-{uuid.uuid4().hex[:6]}@example.com")
    assert r.status_code == 201, r.text


def test_walkin_requires_fresh_step_up(client: TestClient, staff_identity_app_session):
    organizer = _staff(client, "organizer@example.com", step_up=False)
    event_id = organizer.get("/v1/admin/events").json()["events"][0]["id"]
    team_id = organizer.get(f"/v1/admin/events/{event_id}/teams").json()["teams"][0]["id"]
    r = _register(organizer, event_id, team_id, f"nostep-{uuid.uuid4().hex[:6]}@example.com")
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] == "ADMIN_STEP_UP_REQUIRED"
