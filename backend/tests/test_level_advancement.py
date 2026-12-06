"""Explanation period, level lockout and leaderboard-first advancement.

Owner intent: participants are never blocked from the next level by results
processing, evaluation or publication. Advancement is navigation. Each round
opens its explanation ``explain_minutes`` (default 15) before execution, and a
level that has ended is locked out: the participant lands on the leaderboard,
which offers the next level's explanation.
"""

from __future__ import annotations

import io
import zipfile
from datetime import datetime, timedelta

from flow_helpers import (
    TEAM1,
    db_exec,
    enter_workspace,
    flow_client,
    go_live,
    lock_repo,
    open_level_window,
    submit_empty,
)


def _levels(pc):
    return pc.get("/v1/levels")


def _level(pc, level_no: int) -> dict:
    body = _levels(pc).json()
    return next(level for level in body["levels"] if level["level_no"] == level_no)


def _zip_bytes(entries: list[tuple[str, bytes]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries:
            zf.writestr(name, data)
    return buf.getvalue()


def test_explanation_period_defaults_to_15_minutes_before_execution(client):
    go_live(client)
    pc = flow_client(client, TEAM1[0])
    lock_repo(pc).raise_for_status()

    level1 = _level(pc, 1)
    assert level1["explain_minutes"] == 15
    assert level1["explanation_opens_at"] is not None
    starts = datetime.fromisoformat(level1["starts_at"])
    opens = datetime.fromisoformat(level1["explanation_opens_at"])
    assert starts - opens == timedelta(minutes=15)

    content = pc.get("/v1/levels/1/content")
    assert content.status_code == 200, content.text
    body = content.json()
    assert body["explain_minutes"] == 15
    assert body["explanation_opens_at"] is not None
    assert body["closed"] is False
    assert body["accepting_work"] is True


def test_explanation_period_is_configurable_per_stage_and_clamped(client):
    go_live(client)
    db_exec(
        "UPDATE app.stages SET config = jsonb_set(config, '{explain_minutes}', '5') "
        "WHERE kind = 'level' AND ordinal = 1"
    )
    pc = flow_client(client, TEAM1[0])
    lock_repo(pc).raise_for_status()
    level1 = _level(pc, 1)
    assert level1["explain_minutes"] == 5
    starts = datetime.fromisoformat(level1["starts_at"])
    opens = datetime.fromisoformat(level1["explanation_opens_at"])
    assert starts - opens == timedelta(minutes=5)

    # A typo or an absurd value can never open the explanation days early.
    db_exec(
        "UPDATE app.stages SET config = jsonb_set(config, '{explain_minutes}', '99999') "
        "WHERE kind = 'level' AND ordinal = 1"
    )
    assert _level(pc, 1)["explain_minutes"] == 240


def test_level_window_state_is_exposed_and_flips_closed_at_the_deadline(client):
    go_live(client)
    pc = flow_client(client, TEAM1[0])
    lock_repo(pc).raise_for_status()
    level1 = _level(pc, 1)
    assert level1["closed"] is False
    assert level1["accepting_work"] is True

    db_exec("UPDATE app.stages SET ends_at = now() - interval '1 minute' WHERE kind = 'level' AND ordinal = 1")

    level1 = _level(pc, 1)
    assert level1["closed"] is True
    assert level1["accepting_work"] is False


def test_ended_level_is_locked_out_and_next_explanation_stays_reachable(client):
    go_live(client)
    pc = flow_client(client, TEAM1[0])
    lock_repo(pc).raise_for_status()
    enter_workspace(pc, 1).raise_for_status()
    assert submit_empty(pc, 1).status_code == 202

    # The next level's explanation is ungated: the team gate only guards the
    # execution workspace, so advancement is pure navigation.
    assert pc.get("/v1/levels/2/content").status_code == 200

    db_exec("UPDATE app.stages SET ends_at = now() - interval '1 minute' WHERE kind = 'level' AND ordinal = 1")
    response = pc.get("/v1/levels/1/content")
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "ROUND_ENDED"
    repo = pc.get("/v1/repo/tree", params={"level": 1})
    assert repo.status_code == 409, repo.text
    assert repo.json()["error"]["code"] == "ROUND_ENDED"


def test_auto_submit_at_the_deadline_advances_to_the_next_explanation(client):
    go_live(client)
    pc = flow_client(client, TEAM1[0])
    lock_repo(pc).raise_for_status()
    enter_workspace(pc, 1).raise_for_status()
    db_exec("UPDATE app.stages SET ends_at = now() - interval '1 minute' WHERE kind = 'level' AND ordinal = 1")

    from app import auto_submit

    assert auto_submit.scan_and_submit() >= 1

    progress = pc.get("/v1/progress").json()
    assert progress["pointer"] == {"level_no": 2, "node": "explain"}
    # Landing pages after the sweep: the next explanation is readable, the
    # finished level is not.
    assert pc.get("/v1/levels/2/content").status_code == 200
    ended = pc.get("/v1/levels/1/content")
    assert ended.status_code == 409
    assert ended.json()["error"]["code"] == "ROUND_ENDED"


def test_deadline_on_the_explanation_node_is_auto_submitted_too(client):
    """A participant still reading the explanation when the level ends is
    locked out and auto-submitted exactly like one inside the workspace."""
    go_live(client)
    pc = flow_client(client, TEAM1[0])
    lock_repo(pc).raise_for_status()
    # Never enters the workspace: the pointer stays at (1, explain).
    db_exec("UPDATE app.stages SET ends_at = now() - interval '1 minute' WHERE kind = 'level' AND ordinal = 1")

    from app import auto_submit

    assert auto_submit.scan_and_submit() >= 1

    progress = pc.get("/v1/progress").json()
    assert progress["pointer"] == {"level_no": 2, "node": "explain"}
    level1 = next(level for level in progress["levels"] if level["level_no"] == 1)
    assert level1["status"] == "auto_submitted"
    assert enter_workspace(pc, 1).status_code == 409


def test_upload_into_an_ended_level_is_rejected(client):
    go_live(client)
    pc = flow_client(client, TEAM1[0])
    lock_repo(pc).raise_for_status()
    enter_workspace(pc, 1).raise_for_status()
    db_exec("UPDATE app.stages SET ends_at = now() - interval '1 minute' WHERE kind = 'level' AND ordinal = 1")

    response = pc.post(
        "/v1/uploads",
        params={"level": 1},
        files={"file": ("late.zip", _zip_bytes([("a.js", b"late\n")]))},
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "ROUND_ENDED"


def test_no_feedback_leaks_when_a_level_closes(client):
    """Lockout must not become a verdict oracle: points stay null until the
    stage publication marker is set."""
    go_live(client)
    pc = flow_client(client, TEAM1[0])
    lock_repo(pc).raise_for_status()
    enter_workspace(pc, 1).raise_for_status()
    assert submit_empty(pc, 1).status_code == 202
    db_exec("UPDATE app.stages SET ends_at = now() - interval '1 minute' WHERE kind = 'level' AND ordinal = 1")

    points = pc.get("/v1/team/score").json()
    level1 = next(level for level in points["levels"] if level["level_no"] == 1)
    assert level1["released"] is False
    assert level1["points"] is None
    assert level1["score"] is None
    assert level1["components"] == {}


def test_next_level_team_gate_does_not_block_the_explanation(client):
    """The L2 team gate may block the WORKSPACE; it never blocks the next
    level's explanation page (advancement is navigation)."""
    go_live(client)
    pcs = [flow_client(client, email) for email in TEAM1]
    lock_repo(pcs[0]).raise_for_status()
    open_level_window(2)
    assert submit_empty(pcs[0], 1).status_code == 202

    gate = pcs[0].get("/v1/levels/2/gate").json()
    assert gate["allowed"] is False
    assert pcs[0].get("/v1/levels/2/content").status_code == 200
    assert enter_workspace(pcs[0], 2).status_code == 409
