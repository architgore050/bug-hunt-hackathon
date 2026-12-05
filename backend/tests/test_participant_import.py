"""ADM-GAP-03 bulk participant import: parser units + preview/commit endpoints."""

from __future__ import annotations

import uuid

from app.db import app_session
from app.participant_import import parse_csv
from conftest import STAFF_PW, login
from fastapi.testclient import TestClient
from sqlalchemy import text

# --- pure parser units -------------------------------------------------------


def test_parser_happy_path():
    r = parse_csv("email,name,team_name\na@x.com,Alice,Team A\nb@x.com,Bob,Team A\n", max_rows=100)
    assert r.ok
    assert [x.email for x in r.valid_rows] == ["a@x.com", "b@x.com"]


def test_parser_strips_utf8_bom_and_blank_lines():
    r = parse_csv("\ufeffemail,name,team_name\na@x.com,Alice,Team A\n\n", max_rows=100)
    assert r.ok
    assert len(r.valid_rows) == 1


def test_parser_missing_headers_is_fatal():
    r = parse_csv("email,name\na@x.com,Alice\n", max_rows=100)
    assert r.fatal_error == "MISSING_HEADERS"


def test_parser_rejects_credential_column():
    r = parse_csv("email,name,team_name,password\na@x.com,Alice,Team A,x\n", max_rows=100)
    assert r.fatal_error == "CREDENTIAL_COLUMN"


def test_parser_row_errors_and_in_file_duplicates():
    r = parse_csv(
        "email,name,team_name\n"
        "a@x.com,Alice,Team A\n"
        "a@x.com,Alice Again,Team A\n"
        "not-an-email,Bob,Team A\n"
        ",No Email,Team A\n",
        max_rows=100,
    )
    codes = {x.row_number: x.error_code for x in r.invalid_rows}
    assert codes[2] == "DUPLICATE_EMAIL_IN_FILE"
    assert codes[3] == "INVALID_EMAIL"
    assert codes[4] == "MISSING_EMAIL"
    assert len(r.valid_rows) == 1


def test_parser_row_limit_is_fatal():
    rows = "email,name,team_name\n" + "".join(f"u{i}@x.com,U{i},T\n" for i in range(5))
    r = parse_csv(rows, max_rows=3)
    assert r.fatal_error == "TOO_MANY_ROWS"


def test_parser_byte_limit_is_fatal():
    r = parse_csv("email,name,team_name\na@x.com,Alice,T\n", max_rows=100, max_bytes=5)
    assert r.fatal_error == "FILE_TOO_LARGE"


# --- endpoint helpers --------------------------------------------------------


def _staff(client: TestClient, email: str, *, step_up: bool = False) -> TestClient:
    token = login(client, email)["access_token"]
    s = TestClient(client.app)
    s.headers.update({"Authorization": f"Bearer {token}"})
    if step_up:
        assert s.post("/v1/auth/step-up", json={"password": STAFF_PW}).status_code == 200
    return s


def _event(organizer: TestClient, **over) -> str:
    body = {
        "name": "Import Coverage",
        "slug": f"import-{uuid.uuid4().hex[:12]}",
        "duration_minutes": 90,
        "max_participants": 8,
        "max_teams": 4,
        **over,
    }
    r = organizer.post("/v1/admin/events", json=body)
    assert r.status_code == 201, r.text
    return r.json()["event_id"]


def _team(organizer: TestClient, event_id: str, name: str) -> str:
    r = organizer.post(f"/v1/admin/events/{event_id}/teams", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()["team_id"]


def _upload(client: TestClient, event_id: str, csv_text: str, *, create_teams: bool, commit: bool):
    path = f"/v1/admin/events/{event_id}/participants/import/{'commit' if commit else 'preview'}"
    return client.post(
        path,
        files={"file": ("roster.csv", csv_text.encode("utf-8"), "text/csv")},
        params={"create_teams": str(create_teams).lower()},
    )


# --- endpoint flows ----------------------------------------------------------


def test_preview_is_non_mutating_and_reports_counts(client: TestClient, staff_identity_app_session):
    admin = _staff(client, "admin@example.com", step_up=True)
    event_id = _event(admin)
    _team(admin, event_id, "Team A")
    organizer = _staff(client, "organizer@example.com")  # preview needs no step-up
    csv_text = "email,name,team_name\na@x.com,Alice,Team A\nb@x.com,Bob,Team A\nbad,Cara,Team A\n"
    r = _upload(organizer, event_id, csv_text, create_teams=False, commit=False)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_rows"] == 3
    assert body["valid_rows"] == 2
    assert body["invalid_rows"] == 1
    assert body["ok"] is False  # invalid row present
    # No mutation: no team_members created.
    with app_session() as s:
        count = s.execute(
            text(
                "SELECT count(*) FROM app.team_members tm JOIN app.teams t ON t.id = tm.team_id "
                "WHERE t.event_id = CAST(:e AS uuid)"
            ),
            {"e": event_id},
        ).scalar_one()
    assert count == 0


def test_commit_creates_passwordless_members_and_is_idempotent(client: TestClient, staff_identity_app_session):
    admin = _staff(client, "admin@example.com", step_up=True)
    event_id = _event(admin)
    _team(admin, event_id, "Team A")
    csv_text = "email,name,team_name\na@x.com,Alice,Team A\nb@x.com,Bob,Team A\n"
    r = _upload(admin, event_id, csv_text, create_teams=False, commit=True)
    assert r.status_code == 201, r.text
    assert r.json()["result"]["accepted_rows"] == 2
    # Passwordless + attached.
    with app_session() as s:
        rows = s.execute(
            text(
                "SELECT u.email, u.password_hash FROM app.users u "
                "JOIN app.team_members tm ON tm.user_id = u.id "
                "JOIN app.teams t ON t.id = tm.team_id WHERE t.event_id = CAST(:e AS uuid)"
            ),
            {"e": event_id},
        ).all()
    assert {r0[0] for r0 in rows} == {"a@x.com", "b@x.com"}
    assert all(r0[1] is None for r0 in rows)
    # Re-upload identical bytes: idempotent, no duplicates.
    r2 = _upload(admin, event_id, csv_text, create_teams=False, commit=True)
    assert r2.status_code == 201, r2.text
    assert r2.json()["idempotent"] is True
    with app_session() as s:
        members = s.execute(
            text(
                "SELECT count(*) FROM app.team_members tm JOIN app.teams t ON t.id = tm.team_id "
                "WHERE t.event_id = CAST(:e AS uuid)"
            ),
            {"e": event_id},
        ).scalar_one()
    assert members == 2


def test_commit_all_or_nothing_on_invalid_rows(client: TestClient, staff_identity_app_session):
    admin = _staff(client, "admin@example.com", step_up=True)
    event_id = _event(admin)
    _team(admin, event_id, "Team A")
    csv_text = "email,name,team_name\na@x.com,Alice,Team A\nbad,Cara,Team A\n"
    r = _upload(admin, event_id, csv_text, create_teams=False, commit=True)
    assert r.status_code == 422, r.text
    with app_session() as s:
        count = s.execute(text("SELECT count(*) FROM app.users WHERE lower(email) = 'a@x.com'")).scalar_one()
    assert count == 0


def test_commit_requires_admin_step_up(client: TestClient, staff_identity_app_session):
    admin = _staff(client, "admin@example.com", step_up=True)
    event_id = _event(admin)
    _team(admin, event_id, "Team A")
    organizer = _staff(client, "organizer@example.com", step_up=True)
    csv_text = "email,name,team_name\na@x.com,Alice,Team A\n"
    r = _upload(organizer, event_id, csv_text, create_teams=False, commit=True)
    assert r.status_code == 403, r.text


def test_commit_creates_teams_only_with_opt_in(client: TestClient, staff_identity_app_session):
    admin = _staff(client, "admin@example.com", step_up=True)
    event_id = _event(admin)
    csv_text = "email,name,team_name\na@x.com,Alice,Brand New Team\n"
    # Without create_teams the unknown team makes the preview not ok -> 422.
    r = _upload(admin, event_id, csv_text, create_teams=False, commit=True)
    assert r.status_code == 422, r.text
    # With create_teams the team is created and the member attached.
    r2 = _upload(admin, event_id, csv_text, create_teams=True, commit=True)
    assert r2.status_code == 201, r2.text
    assert r2.json()["result"]["created_teams"] == 1


def test_commit_enforces_participant_cap(client: TestClient, staff_identity_app_session):
    admin = _staff(client, "admin@example.com", step_up=True)
    event_id = _event(admin, max_participants=1)
    _team(admin, event_id, "Team A")
    csv_text = "email,name,team_name\na@x.com,Alice,Team A\nb@x.com,Bob,Team A\n"
    r = _upload(admin, event_id, csv_text, create_teams=False, commit=True)
    assert r.status_code == 422, r.text
    with app_session() as s:
        count = s.execute(
            text(
                "SELECT count(DISTINCT tm.user_id) FROM app.team_members tm "
                "JOIN app.teams t ON t.id = tm.team_id WHERE t.event_id = CAST(:e AS uuid)"
            ),
            {"e": event_id},
        ).scalar_one()
    assert count == 0


def test_commit_counts_existing_accounts_toward_cap(client: TestClient, staff_identity_app_session):
    # Existing tenant accounts that are not yet members of THIS event still
    # consume event capacity (the cap counts distinct event members).
    admin = _staff(client, "admin@example.com", step_up=True)
    event_id = _event(admin, max_participants=1)
    _team(admin, event_id, "Team A")
    one = "email,name,team_name\np1.team1@example.com, P1 ,Team A\n"
    r = _upload(admin, event_id, one, create_teams=False, commit=True)
    assert r.status_code == 201, r.text
    # A second existing account would exceed the cap of 1 -> rejected.
    two = "email,name,team_name\np2.team1@example.com, P2 ,Team A\n"
    r2 = _upload(admin, event_id, two, create_teams=False, commit=True)
    assert r2.status_code == 422, r2.text


def test_commit_overlapping_roster_is_clean_not_500(client: TestClient, staff_identity_app_session):
    # A different file (new hash) that re-lists an existing member must not 500;
    # the duplicate membership is skipped and reported.
    admin = _staff(client, "admin@example.com", step_up=True)
    event_id = _event(admin)
    _team(admin, event_id, "Team A")
    first = "email,name,team_name\na@x.com,Alice,Team A\n"
    assert _upload(admin, event_id, first, create_teams=False, commit=True).status_code == 201
    second = "email,name,team_name\na@x.com,Alice,Team A\nc@x.com,Carol,Team A\n"
    r = _upload(admin, event_id, second, create_teams=False, commit=True)
    assert r.status_code == 201, r.text
    result = r.json()["result"]
    assert result["accepted_rows"] == 1
    assert result["skipped_rows"] == 1
    statuses = {row["status"] for row in result["rows"]}
    assert "already_member" in statuses
