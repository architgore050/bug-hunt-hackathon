"""Projector/podium display: the server schedule (or a staff override) decides.

The venue projector must never trust the browser clock. Before the last level
window ends it shows the live standings; from the podium time it shows the
top-three podium only. A staff override is audited and reversible.
"""

from __future__ import annotations

from conftest import login
from fastapi.testclient import TestClient
from flow_helpers import db_exec


def _staff(client, email: str = "organizer@example.com") -> TestClient:
    token = login(client, email)
    c = TestClient(client.app)
    c.headers.update({"Authorization": f"Bearer {token['access_token']}"})
    return c


def _set_level_ends(offset_sql: str) -> None:
    db_exec(f"UPDATE app.stages SET ends_at = now() {offset_sql} WHERE kind = 'level'")


def test_projector_follows_the_schedule_then_podium(client):
    staff = _staff(client)
    # Before the last level window ends: live standings.
    _set_level_ends("+ interval '30 minutes'")
    body = staff.get("/v1/projector").json()
    assert body["mode"] == "leaderboard"
    assert body["source"] == "schedule"
    assert body["podium_at"] is not None
    assert [t["rank"] for t in body["teams"]] == list(range(1, len(body["teams"]) + 1))
    # From the podium time: podium only.
    _set_level_ends("- interval '1 minute'")
    body = staff.get("/v1/projector").json()
    assert body["mode"] == "podium"
    assert len(body["podium"]) <= 3


def test_projector_override_is_staff_audited_and_reversible(client):
    staff = _staff(client)
    _set_level_ends("- interval '1 minute'")
    event_id = staff.get("/v1/admin/events").json()["events"][0]["id"]
    r = staff.post(
        f"/v1/admin/events/{event_id}/projector-override",
        json={"mode": "leaderboard", "reason": "hold the board for a late team"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["mode"] == "leaderboard"
    assert r.json()["source"] == "override"
    auto = staff.post(
        f"/v1/admin/events/{event_id}/projector-override",
        json={"mode": "auto", "reason": "back to the schedule"},
    )
    assert auto.status_code == 200, auto.text
    assert auto.json()["mode"] == "podium"
    assert auto.json()["source"] == "schedule"


def test_projector_is_staff_only(client):
    token = login(client, "p1.team1@example.com")
    pc = TestClient(client.app)
    pc.headers.update({"Authorization": f"Bearer {token['access_token']}"})
    assert pc.get("/v1/projector").status_code in (401, 403, 404)
