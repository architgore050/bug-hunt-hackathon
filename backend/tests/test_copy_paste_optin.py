"""Copy/paste per-level opt-in + runtime penalty (no platform-provided agent).

Server owns truth; penalty percent is a single source of truth (app.
copy_paste_settings, seeded default 25, admin-configurable at runtime, NOT
hardcoded); per-(stage, team) opt-in; transparent append-only scaling of
kind='award' entries.
"""

from __future__ import annotations

import uuid

from app.copy_paste import DEFAULT_PENALTY_PERCENT, opt_in, optin_status, penalty_percent, score_multiplier
from app.db import app_session
from app.scoring import add_ledger_entry
from sqlalchemy import text


def _seeded_stage_team(s):
    row = (
        s.execute(
            text(
                "SELECT st.id AS stage_id, st.event_id, e.tenant_id, t.id AS team_id "
                "FROM app.stages st JOIN app.events e ON e.id = st.event_id JOIN app.teams t ON t.event_id = e.id LIMIT 1"
            )
        )
        .mappings()
        .first()
    )
    assert row is not None, "seeded event/stage/team expected"
    return {k: str(v) for k, v in row.items()}


def test_default_penalty_is_25_and_single_source_of_truth(seeded_db):
    with app_session() as s:
        assert penalty_percent(s) == DEFAULT_PENALTY_PERCENT == 25.0
        # exactly one singleton row; app_api reads it, cannot write it
        assert s.execute(text("SELECT count(*) FROM app.copy_paste_settings")).scalar_one() == 1
        assert s.execute(text("SELECT penalty_percent FROM app.copy_paste_settings WHERE id = TRUE")).scalar_one() == 25


def test_optin_is_per_level_and_idempotent(seeded_db):
    with app_session() as s:
        ctx = _seeded_stage_team(s)
        assert score_multiplier(s, stage_id=ctx["stage_id"], team_id=ctx["team_id"]) == 1.0
        created = opt_in(
            s,
            tenant_id=ctx["tenant_id"],
            event_id=ctx["event_id"],
            stage_id=ctx["stage_id"],
            team_id=ctx["team_id"],
            actor_id=str(uuid.uuid4()),
        )
        assert created is True
        again = opt_in(
            s,
            tenant_id=ctx["tenant_id"],
            event_id=ctx["event_id"],
            stage_id=ctx["stage_id"],
            team_id=ctx["team_id"],
            actor_id=str(uuid.uuid4()),
        )
        assert again is False
        # penalty reduces THIS level only: multiplier = 1 - pct/100 (default 25)
        assert score_multiplier(s, stage_id=ctx["stage_id"], team_id=ctx["team_id"]) == 0.75
        # another level (stage) is blocked again / unaffected
        assert score_multiplier(s, stage_id=str(uuid.uuid4()), team_id=ctx["team_id"]) == 1.0
        status = optin_status(s, stage_id=ctx["stage_id"], team_id=ctx["team_id"])
        assert status["copy_paste_opted_in"] is True
        assert status["copy_paste_blocked"] is False
        assert status["copy_paste_penalty_percent"] == 25.0
        assert status["copy_paste_applied_penalty_percent"] == 25.0
        s.rollback()


def test_award_scaling_is_transparent_and_append_only(seeded_db):
    with app_session() as s:
        ctx = _seeded_stage_team(s)
        opt_in(
            s,
            tenant_id=ctx["tenant_id"],
            event_id=ctx["event_id"],
            stage_id=ctx["stage_id"],
            team_id=ctx["team_id"],
            actor_id=str(uuid.uuid4()),
        )
        entry = add_ledger_entry(
            session=s,
            tenant_id=ctx["tenant_id"],
            event_id=ctx["event_id"],
            stage_id=ctx["stage_id"],
            team_id=ctx["team_id"],
            component="evidence_report",
            kind="award",
            points=10.0,
            reason_code="TEST",
            note="base",
        )
        s.flush()
        row = s.execute(
            text("SELECT points, kind, note FROM app.score_ledger_entries WHERE id = CAST(:id AS uuid)"),
            {"id": entry},
        ).first()
        assert float(row.points) == 7.5, "25% penalty scales the award"
        assert row.kind == "award"
        assert "copy_paste_optin_penalty=25.00%" in row.note
        # append-only: exactly one row, nothing rewritten
        n = s.execute(
            text("SELECT count(*) FROM app.score_ledger_entries WHERE id = CAST(:id AS uuid)"), {"id": entry}
        ).scalar_one()
        assert n == 1
        # penalty kind is never scaled
        pen = add_ledger_entry(
            session=s,
            tenant_id=ctx["tenant_id"],
            event_id=ctx["event_id"],
            stage_id=ctx["stage_id"],
            team_id=ctx["team_id"],
            component="penalty",
            kind="penalty",
            points=-3.0,
            reason_code="TEST_PENALTY",
        )
        s.flush()
        prow = s.execute(
            text("SELECT points FROM app.score_ledger_entries WHERE id = CAST(:id AS uuid)"), {"id": pen}
        ).first()
        assert float(prow.points) == -3.0
        s.rollback()


def test_participant_optin_endpoint_is_per_level_and_server_owned(client):
    """The participant can only REQUEST the opt-in; the server records it per
    (stage, team), idempotently, and reports the runtime penalty back."""
    from flow_helpers import TEAM1, advance_team, enter_workspace, flow_client, go_live, open_level_window

    go_live(client)
    advance_team(client, TEAM1, upto_level=2)
    open_level_window(3)
    pc = flow_client(client, TEAM1[0])
    ws = enter_workspace(pc, 3)
    assert ws.status_code == 200, ws.text
    initial = ws.json()
    assert initial["copy_paste_blocked"] is True
    assert initial["copy_paste_opted_in"] is False
    assert initial["copy_paste_penalty_percent"] == 25.0
    assert initial["copy_paste_applied_penalty_percent"] == 0.0

    r = pc.post("/v1/levels/3/copy-paste-opt-in", json={})
    assert r.status_code == 200, r.text
    accepted = r.json()
    assert accepted["copy_paste_opted_in"] is True
    assert accepted["copy_paste_blocked"] is False
    assert accepted["copy_paste_applied_penalty_percent"] == 25.0
    assert accepted["created"] is True
    # idempotent: accepting again never duplicates the record
    again = pc.post("/v1/levels/3/copy-paste-opt-in", json={}).json()
    assert again["created"] is False
    # the workspace now reflects the server record
    assert enter_workspace(pc, 3).json()["copy_paste_opted_in"] is True
    # NEXT level starts blocked again: the opt-in never carries over
    level1 = pc.get("/v1/levels/1/copy-paste").json()
    assert level1["copy_paste_opted_in"] is False
    assert level1["copy_paste_blocked"] is True
    # The penalty is visible in the participant's per-level points view
    # (server-owned percent) and stays 0 on levels without an opt-in.
    scores = pc.get("/v1/team/score").json()
    by_level = {row["level_no"]: row for row in scores["levels"]}
    assert by_level[3]["copy_paste_penalty_percent"] == 25.0
    assert by_level[1]["copy_paste_penalty_percent"] == 0.0


def _admin_client(client):
    from conftest import STAFF_PW, login
    from fastapi.testclient import TestClient

    adm = login(client, "admin@example.com")
    oc = TestClient(client.app)
    oc.headers.update({"Authorization": f"Bearer {adm['access_token']}"})
    oc.post("/v1/auth/step-up", json={"password": STAFF_PW}).raise_for_status()
    return oc


def test_admin_runtime_penalty_single_source_of_truth(seeded_db, client, staff_identity_app_session):
    # staff_identity_app_session: the penalty write is an admin-plane write
    # (app_api has no INSERT/UPDATE on app.copy_paste_settings), exactly like
    # the feature-flag flip tests.
    oc = _admin_client(client)
    r = oc.get("/v1/admin/copy-paste-penalty")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["penalty_percent"] == 25.0
    assert body["default_penalty_percent"] == 25.0
    assert "copy_paste_settings" in body["source"]
    # runtime change requires admin + step-up
    r = oc.post("/v1/admin/copy-paste-penalty", json={"penalty_percent": 40, "reason": "test"})
    assert r.status_code == 200, r.text
    assert r.json()["penalty_percent"] == 40.0
    assert r.json()["previous_penalty_percent"] == 25.0
    # read back from the single source of truth + scoring sees it
    assert oc.get("/v1/admin/copy-paste-penalty").json()["penalty_percent"] == 40.0
    with app_session() as s:
        assert penalty_percent(s) == 40.0
    # out-of-range rejected
    assert oc.post("/v1/admin/copy-paste-penalty", json={"penalty_percent": 250, "reason": "x"}).status_code == 422
    # audited
    with app_session() as s:
        n = s.execute(
            text("SELECT count(*) FROM audit.entries WHERE action = 'copy_paste.penalty_changed'")
        ).scalar_one()
        assert n >= 1
    # Leave the single source of truth at its seeded default so a later test
    # in the same session does not depend on file order.
    assert (
        oc.post("/v1/admin/copy-paste-penalty", json={"penalty_percent": 25, "reason": "test cleanup"}).status_code
        == 200
    )


def test_levels_one_and_two_hard_block_the_opt_in(client):
    """L1/L2 are not penalty levels: the endpoint refuses, and a stale row is
    ignored by the scoring multiplier and by the participant status block."""
    from app.copy_paste import hard_blocked_status
    from flow_helpers import TEAM1, flow_client, go_live, lock_repo

    go_live(client)
    pc = flow_client(client, TEAM1[0])
    lock_repo(pc).raise_for_status()
    for level in (1, 2):
        r = pc.post(f"/v1/levels/{level}/copy-paste-opt-in", json={})
        assert r.status_code == 409, r.text
        assert r.json()["error"]["code"] == "COPY_PASTE_NOT_OPTIONAL"
        status = pc.get(f"/v1/levels/{level}/copy-paste").json()
        assert status["copy_paste_blocked"] is True
        assert status["copy_paste_opted_in"] is False

    with app_session() as s:
        stage = s.execute(text("SELECT id FROM app.stages WHERE kind='level' AND ordinal=1")).first()
        team = s.execute(text("SELECT id FROM app.teams LIMIT 1")).first()
        event = s.execute(text("SELECT id, tenant_id FROM app.events LIMIT 1")).first()
        actor = s.execute(text("SELECT id FROM app.users LIMIT 1")).scalar_one()
        s.execute(
            text(
                "INSERT INTO app.copy_paste_optins "
                "(id, tenant_id, event_id, stage_id, team_id, accepted_by, accepted_at) "
                "VALUES (CAST(:i AS uuid), CAST(:ten AS uuid), CAST(:e AS uuid), CAST(:st AS uuid), "
                "CAST(:t AS uuid), CAST(:a AS uuid), now()) ON CONFLICT DO NOTHING"
            ),
            {
                "i": str(uuid.uuid4()),
                "ten": str(event[1]),
                "e": str(event[0]),
                "st": str(stage[0]),
                "t": str(team[0]),
                "a": str(actor),
            },
        )
        # The stale opt-in row exists, yet a Level 1 award is never scaled.
        assert score_multiplier(s, stage_id=str(stage[0]), team_id=str(team[0])) == 1.0
        hard = hard_blocked_status(s, stage_id=str(stage[0]), team_id=str(team[0]))
        assert hard["copy_paste_blocked"] is True
        assert hard["copy_paste_opted_in"] is False
        assert hard["copy_paste_applied_penalty_percent"] == 0.0
        s.rollback()
