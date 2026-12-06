"""Leader-only, one-time team-name confirmation after the registration import.

The import derives a provisional team name from the Google Form row (there is
no team-name field). The form submitter is the team leader and may confirm or
replace that name once; non-leaders never can, and a confirmed name is final.
Authorization is resolved from the database membership, never from the body.
"""

from __future__ import annotations

from app.db import app_session
from conftest import login
from fastapi.testclient import TestClient
from sqlalchemy import text

LEADER = "p1.team1@example.com"  # first seeded member of Team Lambda
NON_LEADER = "p2.team1@example.com"


def _team(name: str = "Team Lambda") -> dict:
    with app_session() as s:
        return dict(
            s.execute(text("SELECT id, name, name_provisional FROM app.teams WHERE name = :n"), {"n": name})
            .mappings()
            .one()
        )


def _set_provisional(team_id: str, value: bool = True, name: str | None = None) -> None:
    with app_session() as s:
        if name is None:
            s.execute(
                text("UPDATE app.teams SET name_provisional = :v WHERE id = CAST(:t AS uuid)"),
                {"v": value, "t": team_id},
            )
        else:
            s.execute(
                text("UPDATE app.teams SET name_provisional = :v, name = :n WHERE id = CAST(:t AS uuid)"),
                {"v": value, "n": name, "t": team_id},
            )


def _participant(client: TestClient, email: str) -> TestClient:
    token = login(client, email)["access_token"]
    pc = TestClient(client.app)
    pc.headers.update({"Authorization": f"Bearer {token}"})
    return pc


def test_leader_confirms_and_renames_provisional_team(client):
    team = _team()
    _set_provisional(team["id"], True)
    pc = _participant(client, LEADER)

    me = pc.get("/v1/me").json()
    assert me["team"]["id"] == str(team["id"])
    assert me["team"]["is_lead"] is True
    assert me["team"]["name_provisional"] is True

    r = pc.patch("/v1/team", json={"name": "  The   Debuggers  "})
    assert r.status_code == 200, r.text
    assert r.json()["team_name"] == "The Debuggers"  # server normalizes whitespace
    assert r.json()["name_provisional"] is False

    after = _team("The Debuggers")
    assert after["name_provisional"] is False
    with app_session() as s:
        audit = s.execute(
            text(
                "SELECT details FROM audit.entries WHERE action = 'team.name_confirmed' "
                "AND entity_id = :t ORDER BY seq DESC LIMIT 1"
            ),
            {"t": str(team["id"])},
        ).scalar_one()
    assert audit["name"] == "The Debuggers"
    assert audit["previous_name"] == "Team Lambda"
    assert audit["renamed"] is True


def test_non_leader_cannot_rename(client):
    team = _team()
    _set_provisional(team["id"], True)
    pc = _participant(client, NON_LEADER)

    me = pc.get("/v1/me").json()
    assert me["team"]["is_lead"] is False

    r = pc.patch("/v1/team", json={"name": "Hijacked Name"})
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] == "AUTH_FORBIDDEN"
    assert _team()["name_provisional"] is True
    assert _team()["name"] == "Team Lambda"


def test_confirmed_name_is_final_but_replay_succeeds(client):
    team = _team()
    _set_provisional(team["id"], False, name="Final Name")
    pc = _participant(client, LEADER)

    replay = pc.patch("/v1/team", json={"name": "Final Name"})
    assert replay.status_code == 200, replay.text
    assert replay.json()["replay"] is True

    changed = pc.patch("/v1/team", json={"name": "Another Name"})
    assert changed.status_code == 422, changed.text
    assert changed.json()["error"]["code"] == "VALIDATION_ERROR"
    assert _team("Final Name")["name_provisional"] is False


def test_rename_rejects_name_already_used_in_event(client):
    team = _team()
    _set_provisional(team["id"], True)
    pc = _participant(client, LEADER)

    r = pc.patch("/v1/team", json={"name": "Team Vector"})
    assert r.status_code == 422, r.text
    assert "already uses that name" in r.json()["error"]["details"]["name"]
    assert _team()["name_provisional"] is True


def test_rename_validates_name(client):
    team = _team()
    _set_provisional(team["id"], True)
    pc = _participant(client, LEADER)

    assert pc.patch("/v1/team", json={"name": " x "}).status_code == 422
    assert pc.patch("/v1/team", json={"name": "x" * 121}).status_code == 422
    assert pc.patch("/v1/team", json={"name": "bad\x00name"}).status_code == 422
    assert _team()["name_provisional"] is True
