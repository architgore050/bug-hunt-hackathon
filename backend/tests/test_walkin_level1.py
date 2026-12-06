"""Walk-in team Level 1 head start (DEC-6): average credit, Level 2 pointer.

Covered here:
- the credit is the average of the other teams' Level 1 ledger points,
  computed server-side and recorded as an append-only adjustment;
- the empty average (no other team scored) is a 0 marker;
- a team that already has Level 1 points is topped up to the average;
- walk-in credits are excluded from later averages;
- the marker is written once (re-runs never double-credit) and audited;
- members start at Level 2 but can still view, draft and submit Level 1;
- joining after Level 1 ends keeps the existing Level 1 behaviour.
"""

from __future__ import annotations

import uuid
from contextlib import contextmanager as _admin_contextmanager

from conftest import ADMIN_URL, STAFF_PW, login
from fastapi.testclient import TestClient
from flow_helpers import (
    db_exec,
    enter_workspace,
    flow_client,
    go_live,
    lock_repo,
    open_level_window,
    submit_empty,
)
from sqlalchemy import create_engine as _admin_create_engine
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker as _admin_sessionmaker

_admin_engine_obj = _admin_create_engine(ADMIN_URL)
_AdminSessionMaker = _admin_sessionmaker(bind=_admin_engine_obj, expire_on_commit=False)


@_admin_contextmanager
def admin_session():
    s = _AdminSessionMaker()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def _staff(client: TestClient, email: str) -> TestClient:
    signed_in = login(client, email, STAFF_PW)
    staff = TestClient(client.app)
    staff.headers.update({"Authorization": f"Bearer {signed_in['access_token']}"})
    return staff


def _admin(client: TestClient) -> TestClient:
    admin = _staff(client, "admin@example.com")
    admin.post("/v1/auth/step-up", json={"password": STAFF_PW}).raise_for_status()
    return admin


def _organizer(client: TestClient) -> TestClient:
    organizer = _staff(client, "organizer@example.com")
    organizer.post("/v1/auth/step-up", json={"password": STAFF_PW}).raise_for_status()
    return organizer


def _setup(client) -> str:
    event_id = go_live(client)
    open_level_window(1, minutes=60)
    return event_id


def _level1_stage_id() -> str:
    from app.db import app_session

    with app_session() as s:
        return str(s.execute(text("SELECT id FROM app.stages WHERE kind = 'level' AND ordinal = 1")).scalar_one())


def _seeded_team_id(name: str) -> str:
    from app.db import app_session

    with app_session() as s:
        return str(s.execute(text("SELECT id FROM app.teams WHERE name = :n"), {"n": name}).scalar_one())


def _adjust(admin: TestClient, stage_id: str, team_id: str, points: float, reason: str = "test L1 points") -> None:
    response = admin.post(
        "/v1/admin/adjustments",
        json={"stage_id": stage_id, "team_id": team_id, "points": points, "reason": reason},
    )
    assert response.status_code == 200, response.text


def _create_team(organizer: TestClient, event_id: str, name: str) -> str:
    response = organizer.post(f"/v1/admin/events/{event_id}/teams", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()["team_id"]


def _register(organizer: TestClient, event_id: str, team_id: str, email: str, name: str = "Walk-in Member"):
    return organizer.post(
        f"/v1/admin/events/{event_id}/participants",
        json={"email": email, "name": name, "team_id": team_id},
    )


def _walkin_member(client: TestClient, organizer: TestClient, admin: TestClient, event_id: str, team_id: str):
    """Register a passwordless walk-in, set a known password, return a client."""
    email = f"walkin-{uuid.uuid4().hex[:10]}@example.com"
    response = _register(organizer, event_id, team_id, email)
    assert response.status_code == 201, response.text
    participant_id = response.json()["participant_id"]
    reset = admin.post(
        f"/v1/admin/users/{participant_id}/password-reset",
        json={"password": STAFF_PW},
    )
    assert reset.status_code == 200, reset.text
    return flow_client(client, email), participant_id


def _walkin_entries(event_id: str, team_id: str) -> list[dict]:
    from app.db import app_session

    with app_session() as s:
        rows = (
            s.execute(
                text(
                    "SELECT id, points, note, actor_id, reason_code FROM app.score_ledger_entries "
                    "WHERE event_id = CAST(:e AS uuid) AND team_id = CAST(:t AS uuid) "
                    "AND reason_code = 'WALKIN_L1_AVERAGE' ORDER BY created_at, id"
                ),
                {"e": event_id, "t": team_id},
            )
            .mappings()
            .all()
        )
    return [dict(r) for r in rows]


def _pointer(email: str) -> dict | None:
    from app.db import app_session

    with app_session() as s:
        row = (
            s.execute(
                text(
                    "SELECT ptr.level_no, ptr.node FROM app.participant_pointers ptr "
                    "JOIN app.users u ON u.id = ptr.user_id WHERE u.email = :e"
                ),
                {"e": email},
            )
            .mappings()
            .first()
        )
    return dict(row) if row else None


def _level_status(email: str, level_no: int) -> str | None:
    from app.db import app_session

    with app_session() as s:
        row = s.execute(
            text(
                "SELECT pp.status FROM app.participant_progress pp "
                "JOIN app.users u ON u.id = pp.user_id WHERE u.email = :e AND pp.level_no = :l"
            ),
            {"e": email, "l": level_no},
        ).first()
    return str(row[0]) if row else None


def _email_of(pc: TestClient) -> str:
    return pc.get("/v1/me").json()["email"]


def test_walkin_team_gets_average_of_other_teams_level1_points(client, staff_identity_app_session):
    event_id = _setup(client)
    admin = _admin(client)
    organizer = _organizer(client)
    stage_id = _level1_stage_id()
    _adjust(admin, stage_id, _seeded_team_id("Team Lambda"), 120)
    _adjust(admin, stage_id, _seeded_team_id("Team Vector"), 80)

    team_id = _create_team(organizer, event_id, f"Walk-in average {uuid.uuid4().hex[:6]}")
    member, _ = _walkin_member(client, organizer, admin, event_id, team_id)

    entries = _walkin_entries(event_id, team_id)
    assert len(entries) == 1
    assert float(entries[0]["points"]) == 100.00
    assert entries[0]["actor_id"] is not None
    assert "average: 100.00 across 2 team(s)" in entries[0]["note"]

    assert _pointer(_email_of(member)) == {"level_no": 2, "node": "explain"}
    assert _level_status(_email_of(member), 1) == "available"
    assert _level_status(_email_of(member), 2) == "locked"

    # The credit and the pointer move are audited.
    from app.db import app_session

    with app_session() as s:
        actions = {
            row[0]
            for row in s.execute(
                text(
                    "SELECT action FROM audit.entries WHERE action IN ('team.walkin_level1_credit', 'participant.registered')"
                )
            ).all()
        }
    assert "team.walkin_level1_credit" in actions

    # A second member joins the already-credited team: no second credit, same
    # Level 2 head start.
    second, _ = _walkin_member(client, organizer, admin, event_id, team_id)
    assert len(_walkin_entries(event_id, team_id)) == 1
    assert _pointer(_email_of(second)) == {"level_no": 2, "node": "explain"}


def test_walkin_team_with_no_other_points_gets_zero_marker(client, staff_identity_app_session):
    event_id = _setup(client)
    admin = _admin(client)
    organizer = _organizer(client)
    team_id = _create_team(organizer, event_id, f"Walk-in empty {uuid.uuid4().hex[:6]}")
    member, _ = _walkin_member(client, organizer, admin, event_id, team_id)

    entries = _walkin_entries(event_id, team_id)
    assert len(entries) == 1
    assert float(entries[0]["points"]) == 0
    assert "average: 0 across 0 team(s)" in entries[0]["note"]
    assert _pointer(_email_of(member)) == {"level_no": 2, "node": "explain"}


def test_walkin_credit_tops_up_existing_points_and_excludes_walkin_credits(client, staff_identity_app_session):
    event_id = _setup(client)
    admin = _admin(client)
    organizer = _organizer(client)
    stage_id = _level1_stage_id()
    _adjust(admin, stage_id, _seeded_team_id("Team Lambda"), 100)
    _adjust(admin, stage_id, _seeded_team_id("Team Vector"), 50)

    # A team that already holds Level 1 points is topped up to the average
    # (75), never pushed above it and never credited negatively.
    topped_up = _create_team(organizer, event_id, f"Walk-in partial {uuid.uuid4().hex[:6]}")
    _adjust(admin, stage_id, topped_up, 30)
    _walkin_member(client, organizer, admin, event_id, topped_up)
    entries = _walkin_entries(event_id, topped_up)
    assert len(entries) == 1
    assert float(entries[0]["points"]) == 45.00  # 75 average - 30 own points

    # A team above the average gets a 0 marker, not a negative credit.
    above = _create_team(organizer, event_id, f"Walk-in above {uuid.uuid4().hex[:6]}")
    _adjust(admin, stage_id, above, 200)
    _walkin_member(client, organizer, admin, event_id, above)
    entries = _walkin_entries(event_id, above)
    assert len(entries) == 1
    assert float(entries[0]["points"]) == 0

    # The next walk-in's average ignores the earlier walk-in credit entries:
    # (100 + 50 + 30 + 200) / 4 = 95, not something inflated by the 45 credit.
    later = _create_team(organizer, event_id, f"Walk-in later {uuid.uuid4().hex[:6]}")
    _walkin_member(client, organizer, admin, event_id, later)
    entries = _walkin_entries(event_id, later)
    assert len(entries) == 1
    assert float(entries[0]["points"]) == 95.00


def test_walkin_average_rounds_half_up_to_two_decimals(client, staff_identity_app_session):
    event_id = _setup(client)
    admin = _admin(client)
    organizer = _organizer(client)
    stage_id = _level1_stage_id()
    # 10 + 10 + 11 = 31 / 3 = 10.333... -> 10.33; and a .005 tie rounds up.
    _adjust(admin, stage_id, _seeded_team_id("Team Lambda"), 10)
    _adjust(admin, stage_id, _seeded_team_id("Team Vector"), 10.01)
    team_id = _create_team(organizer, event_id, f"Walk-in rounding {uuid.uuid4().hex[:6]}")
    _walkin_member(client, organizer, admin, event_id, team_id)
    # (10 + 10.01) / 2 = 10.005 -> 10.01 half-up
    assert float(_walkin_entries(event_id, team_id)[0]["points"]) == 10.01


def test_reversed_walkin_credit_does_not_distort_the_next_average(client, staff_identity_app_session):
    event_id = _setup(client)
    admin = _admin(client)
    organizer = _organizer(client)
    stage_id = _level1_stage_id()
    _adjust(admin, stage_id, _seeded_team_id("Team Lambda"), 100)

    first = _create_team(organizer, event_id, f"Walk-in reversed {uuid.uuid4().hex[:6]}")
    _walkin_member(client, organizer, admin, event_id, first)
    assert float(_walkin_entries(event_id, first)[0]["points"]) == 100.00

    # An organizer reverses the walk-in credit (append-only correction).
    from app import scoring
    from app.db import app_session

    with app_session() as s:
        entry_id = s.execute(
            text(
                "SELECT id FROM app.score_ledger_entries WHERE team_id = CAST(:t AS uuid) "
                "AND reason_code = 'WALKIN_L1_AVERAGE'"
            ),
            {"t": first},
        ).scalar_one()
        scoring.reverse_ledger_entry(s, str(entry_id), None, "test reversal of the walk-in credit")

    # The next walk-in still averages only genuinely earned points (100), not
    # the reversed credit pair (which would net to 0).
    second = _create_team(organizer, event_id, f"Walk-in after reversal {uuid.uuid4().hex[:6]}")
    _walkin_member(client, organizer, admin, event_id, second)
    assert float(_walkin_entries(event_id, second)[0]["points"]) == 100.00
    # The reversed team is not re-credited by the next registration.
    _walkin_member(client, organizer, admin, event_id, first)
    assert len(_walkin_entries(event_id, first)) == 1


def test_walkin_head_start_revisits_level1_and_opens_level2(client, staff_identity_app_session):
    event_id = _setup(client)
    admin = _admin(client)
    organizer = _organizer(client)
    open_level_window(2, minutes=60)
    team_id = _create_team(organizer, event_id, f"Walk-in head start {uuid.uuid4().hex[:6]}")
    member, _ = _walkin_member(client, organizer, admin, event_id, team_id)

    # The team lead locks the repo like any other team.
    lock_repo(member).raise_for_status()

    # Level 2 opens for the team despite nobody having finished Level 1.
    gate = member.get("/v1/levels/2/gate").json()
    assert gate["allowed"] is True, gate
    assert enter_workspace(member, 2).status_code == 200

    # Level 1 is still reachable: workspace, draft and submit.
    assert enter_workspace(member, 1).status_code == 200
    draft = member.put("/v1/levels/1/draft", json={"payload": {"flags": []}})
    assert draft.status_code == 200, draft.text
    submitted = submit_empty(member, 1)
    assert submitted.status_code == 202, submitted.text

    # The submission never moves the pointer backwards (it is at Level 2 exec).
    levels = member.get("/v1/levels").json()
    assert levels["pointer"] == {"level_no": 2, "node": "exec"}
    assert _level_status(_email_of(member), 1) == "submitted"
    # Once Level 1 is done, the revisit closes; Level 2 stays open.
    assert enter_workspace(member, 1).status_code == 409
    assert enter_workspace(member, 2).status_code == 200


def test_walkin_level1_revisit_closes_when_level1_window_ends(client, staff_identity_app_session):
    """DEC-6 head start is a revisit allowance, not a permanent back door: a
    level that has ended is no longer revisitable (lockout rule)."""
    event_id = _setup(client)
    admin = _admin(client)
    organizer = _organizer(client)
    open_level_window(2, minutes=60)
    team_id = _create_team(organizer, event_id, f"Walk-in lockout {uuid.uuid4().hex[:6]}")
    member, _ = _walkin_member(client, organizer, admin, event_id, team_id)
    lock_repo(member).raise_for_status()
    assert enter_workspace(member, 1).status_code == 200

    db_exec("UPDATE app.stages SET ends_at = now() - interval '1 minute' WHERE kind = 'level' AND ordinal = 1")

    levels = member.get("/v1/levels").json()
    level1 = next(level for level in levels["levels"] if level["level_no"] == 1)
    assert level1["revisitable"] is False
    assert level1["closed"] is True
    progress = member.get("/v1/progress").json()
    progress1 = next(level for level in progress["levels"] if level["level_no"] == 1)
    assert progress1["revisitable"] is False
    assert enter_workspace(member, 1).status_code == 409


def test_walkin_level1_revisit_is_auto_submitted_without_moving_pointer(client, staff_identity_app_session):
    event_id = _setup(client)
    admin = _admin(client)
    organizer = _organizer(client)
    open_level_window(2, minutes=60)
    team_id = _create_team(organizer, event_id, f"Walk-in auto {uuid.uuid4().hex[:6]}")
    member, _ = _walkin_member(client, organizer, admin, event_id, team_id)
    lock_repo(member).raise_for_status()
    assert enter_workspace(member, 2).status_code == 200
    assert enter_workspace(member, 1).status_code == 200
    member.put("/v1/levels/1/draft", json={"payload": {"flags": []}}).raise_for_status()

    # The Level 1 deadline passes: the revisit draft is auto-submitted like
    # any other in-flight Level 1 work, and the Level 2 pointer stays put.
    db_exec("UPDATE app.stages SET ends_at = now() - interval '10 minutes' WHERE kind = 'level' AND ordinal = 1")
    from app import auto_submit

    assert auto_submit.scan_and_submit() >= 1

    assert _pointer(_email_of(member)) == {"level_no": 2, "node": "exec"}
    assert _level_status(_email_of(member), 1) == "auto_submitted"


def test_walkin_joined_after_level1_ends_keeps_existing_behaviour(client, staff_identity_app_session):
    event_id = _setup(client)
    admin = _admin(client)
    organizer = _organizer(client)
    db_exec(
        "UPDATE app.stages SET status = 'ended', ends_at = now() - interval '1 minute' "
        "WHERE kind = 'level' AND ordinal = 1"
    )

    team_id = _create_team(organizer, event_id, f"Walk-in late {uuid.uuid4().hex[:6]}")
    member, _ = _walkin_member(client, organizer, admin, event_id, team_id)

    assert _walkin_entries(event_id, team_id) == []
    # First touch initializes the normal Level 1 flow.
    member.get("/v1/levels").raise_for_status()
    assert _pointer(_email_of(member)) == {"level_no": 1, "node": "explain"}
    assert _level_status(_email_of(member), 1) == "locked"
