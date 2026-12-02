"""DB-4 multi-event participant-state isolation (PLAN §7 test 2 — key-gated).

One user, two events, one tenant: participant state (pointer, per-level
progress, drafts) must be fully independent per event. The assertions exercise
the event-scoped production queries directly — flow.get_pointer /
get_all_progress / get_level_status / set_level_status / advance_pointer /
teammate_view / compute_gate, the auto-submit deadline path
(auto_submit._auto_submit_one, whose event authority is the stage row), and
the participant API routes for the event the interim D-2 membership resolution
selects.

KEY GATE: the two-event row shape (two pointer rows per user etc.) is only
legal under the 0025 event-scoped unique keys; under the old user-global keys
the second row cannot exist and every mutation is user-global. The module is
skipped unless all three of Archit's constraints are present.

SQL-LEVEL FIXTURES: the participant API still cannot express two events for
one user (membership resolution is one event per request; an explicit
active-event selection contract is the planned upgrade, pending owner Q3).
Event B — same tenant, 'configured' with a newer created_at, its own four
level stages and a team whose sole member is the multi-membership user — is
therefore created via app_session SQL, and its participant rows via the
production flow.init_participant_flow call with B's event id. Because event A
(the seeded event, driven live) is live and B is configured, the D-2 ordering
deterministically resolves the user to event A, so the API legs (draft save,
manual submit, recovery, repo lock) drive event A while B's rows stand as the
isolation control. This file is authored in Wave 2 and activates with the
0025 keys (Wave 5); the draft-save leg additionally assumes the Wave-5
conflict-target flip to ON CONFLICT (event_id, author_id, level_no).
"""

from __future__ import annotations

import json
import uuid

import pytest
from app import auto_submit, flow
from app.db import app_session, db_now
from flow_helpers import enter_workspace, flow_client, go_live, lock_repo, open_level_window, submit_empty
from sqlalchemy import text
from sqlalchemy.exc import InterfaceError, OperationalError

MULTI_EMAIL = "p1.team1@example.com"


def _event_scoped_keys_present() -> bool:
    """The three 0025 event-scoped unique keys exist in this database."""
    try:
        with app_session() as s:
            present = s.execute(
                text(
                    "SELECT count(*) = 3 FROM pg_constraint WHERE conname IN ("
                    "'ux_participant_pointers_event_user', "
                    "'ux_participant_progress_event_user_level', "
                    "'ux_level_drafts_event_author_level')"
                )
            ).scalar_one()
    except (OperationalError, InterfaceError):
        # No reachable test database at collection time (the per-test fixtures
        # own DB bootstrapping); skip honestly instead of failing collection.
        return False
    return bool(present)


if not _event_scoped_keys_present():
    pytest.skip(
        "multi-event isolation tests require Archit's 0025 event-scoped keys "
        "(upstream PR #93); not present on this branch",
        allow_module_level=True,
    )


def _scalar(stmt: str, params: dict):
    with app_session() as s:
        return s.execute(text(stmt), params).scalar_one()


def _rows(stmt: str, params: dict) -> list[dict]:
    with app_session() as s:
        return [dict(r) for r in s.execute(text(stmt), params).mappings().all()]


def _draft_row(event_id: str, user_id: str, level_no: int) -> dict | None:
    rows = _rows(
        "SELECT payload, version FROM app.level_drafts "
        "WHERE author_id = CAST(:u AS uuid) AND event_id = CAST(:e AS uuid) AND level_no = :l",
        {"u": user_id, "e": event_id, "l": level_no},
    )
    return rows[0] if rows else None


def _pointer_position(event_id: str, user_id: str) -> tuple[int, str] | None:
    with app_session() as s:
        ptr = flow.get_pointer(s, event_id, user_id)
    return (int(ptr["level_no"]), str(ptr["node"])) if ptr else None


def _level_status(event_id: str, user_id: str, level_no: int) -> str | None:
    with app_session() as s:
        return flow.get_level_status(s, event_id, user_id, level_no)


def _insert_draft(event_id: str, user_id: str, level_no: int, payload: dict) -> None:
    with app_session() as s:
        s.execute(
            text(
                "INSERT INTO app.level_drafts (id, author_id, event_id, level_no, payload, version) "
                "VALUES (CAST(:id AS uuid), CAST(:u AS uuid), CAST(:e AS uuid), :l, CAST(:p AS jsonb), 1)"
            ),
            {"id": str(uuid.uuid4()), "u": user_id, "e": event_id, "l": level_no, "p": json.dumps(payload)},
        )


def _set_stage(event_id: str, ordinal: int, **columns: str) -> None:
    assignments = ", ".join(f"{name} = {value}" for name, value in columns.items())
    with app_session() as s:
        s.execute(
            text(
                f"UPDATE app.stages SET {assignments} "
                f"WHERE event_id = CAST(:e AS uuid) AND kind = 'level' AND ordinal = :n"
            ),
            {"e": event_id, "n": ordinal},
        )


@pytest.fixture()
def world(client):
    """One tenant, one user, two events; returns the context dict.

    Event A is the seeded event (driven live by go_live BEFORE event B exists,
    because the admin helpers pick the newest event). Event B is SQL-inserted
    in the same tenant: 'configured' with a newer created_at, four level
    stages (L1/L2 active with open windows), a team whose sole member is the
    multi-membership user, and participant rows created through the production
    flow.init_participant_flow for event B.
    """
    event_a = go_live(client)
    event_b = str(uuid.uuid4())
    team_b = str(uuid.uuid4())
    slug = f"db4-isolation-{uuid.uuid4().hex[:12]}"
    with app_session() as s:
        tenant_id = str(
            s.execute(text("SELECT tenant_id FROM app.events WHERE id = CAST(:e AS uuid)"), {"e": event_a}).scalar_one()
        )
        multi_id = str(s.execute(text("SELECT id FROM app.users WHERE email = :m"), {"m": MULTI_EMAIL}).scalar_one())
        team_a = str(
            s.execute(
                text(
                    "SELECT t.id FROM app.teams t JOIN app.team_members tm ON tm.team_id = t.id "
                    "JOIN app.events e ON e.id = t.event_id "
                    "WHERE tm.user_id = CAST(:u AS uuid) AND e.id = CAST(:e AS uuid)"
                ),
                {"u": multi_id, "e": event_a},
            ).scalar_one()
        )
        s.execute(
            text(
                "INSERT INTO app.events (id, tenant_id, slug, name, status, timezone, duration_minutes, "
                "rules_version, config, created_at) VALUES (CAST(:id AS uuid), CAST(:t AS uuid), :slug, "
                "'DB-4 Isolation Event B', 'configured', 'UTC', 120, 1, CAST(:cfg AS jsonb), "
                "now() + interval '1 minute')"
            ),
            {"id": event_b, "t": tenant_id, "slug": slug, "cfg": json.dumps({})},
        )
        for ordinal in (1, 2, 3, 4):
            status, window = (
                ("active", "now() - interval '1 hour', now() + interval '2 hours'")
                if ordinal <= 2
                else ("draft", "NULL, NULL")
            )
            s.execute(
                text(
                    "INSERT INTO app.stages (id, event_id, name, kind, ordinal, status, starts_at, ends_at, config) "
                    f"VALUES (CAST(:id AS uuid), CAST(:e AS uuid), :name, 'level', :ordinal, '{status}', "
                    f"{window}, CAST(:cfg AS jsonb))"
                ),
                {
                    "id": str(uuid.uuid4()),
                    "e": event_b,
                    "name": f"Level {ordinal}",
                    "ordinal": ordinal,
                    "cfg": json.dumps({}),
                },
            )
        s.execute(
            text(
                "INSERT INTO app.teams (id, event_id, name, join_code) "
                "VALUES (CAST(:id AS uuid), CAST(:e AS uuid), 'Team DB-4 B', :code)"
            ),
            {"id": team_b, "e": event_b, "code": uuid.uuid4().hex[:10]},
        )
        s.execute(
            text(
                "INSERT INTO app.team_members (id, team_id, user_id, is_lead) "
                "VALUES (CAST(:id AS uuid), CAST(:t AS uuid), CAST(:u AS uuid), true)"
            ),
            {"id": str(uuid.uuid4()), "t": team_b, "u": multi_id},
        )
        # B's participant rows through the production insert path (legal only
        # under the 0025 event-scoped keys — the reason this module is gated).
        flow.init_participant_flow(s, event_b, multi_id)

    with app_session() as s:
        b_progress = flow.get_all_progress(s, event_b, multi_id)
    assert [row["level_no"] for row in b_progress] == [1, 2, 3, 4]
    assert all(row["status"] == "locked" for row in b_progress)
    return {
        "event_a": event_a,
        "event_b": event_b,
        "tenant_id": tenant_id,
        "multi_id": multi_id,
        "team_a": team_a,
        "team_b": team_b,
    }


def test_pointer_and_progress_mutations_are_event_scoped(world):
    """A pointer/progress mutation in A leaves B's rows byte-identical."""
    ctx = world
    assert _pointer_position(ctx["event_b"], ctx["multi_id"]) == (1, "explain")

    with app_session() as s:
        flow.advance_pointer(s, ctx["event_a"], ctx["multi_id"], 1, "exec")
        flow.set_level_status(s, ctx["event_a"], ctx["multi_id"], 1, "in_progress")

    assert _pointer_position(ctx["event_a"], ctx["multi_id"]) == (1, "exec")
    assert _pointer_position(ctx["event_b"], ctx["multi_id"]) == (1, "explain")
    assert _level_status(ctx["event_a"], ctx["multi_id"], 1) == "in_progress"
    assert _level_status(ctx["event_b"], ctx["multi_id"], 1) == "locked"

    with app_session() as s:
        progress_a = flow.get_all_progress(s, ctx["event_a"], ctx["multi_id"])
        progress_b = flow.get_all_progress(s, ctx["event_b"], ctx["multi_id"])
        roster_b = flow.teammate_view(s, ctx["event_b"], ctx["team_b"])

    assert [row["status"] for row in progress_a] == ["in_progress", "locked", "locked", "locked"]
    assert [row["status"] for row in progress_b] == ["locked", "locked", "locked", "locked"]
    # teammate_view reads ONLY event B's rows: the user's A-progress (in_progress)
    # must not leak into B's roster view.
    mine = next(row for row in roster_b if str(row["id"]) == ctx["multi_id"])
    assert mine["l1"] == "locked"
    assert (mine["pointer_level"], mine["pointer_node"]) == (1, "explain")


def test_gate_reads_are_event_scoped(world, client):
    """Gates read their own event's repo choice, stage and team progress."""
    ctx = world
    pc = flow_client(client, MULTI_EMAIL)
    # A's repo lock only unlocks A's level-1 gate; B's team has no choice row.
    lock_repo(pc).raise_for_status()
    open_level_window(2)

    with app_session() as s:
        now = db_now(s)
        gate_a1 = flow.compute_gate(s, ctx["event_a"], ctx["multi_id"], ctx["team_a"], 1, now)
        gate_b1 = flow.compute_gate(s, ctx["event_b"], ctx["multi_id"], ctx["team_b"], 1, now)
        gate_a2 = flow.compute_gate(s, ctx["event_a"], ctx["multi_id"], ctx["team_a"], 2, now)
        gate_b2 = flow.compute_gate(s, ctx["event_b"], ctx["multi_id"], ctx["team_b"], 2, now)

    assert gate_a1["allowed"] is True
    assert gate_b1["allowed"] is False
    assert "team lead" in gate_b1["reason"].lower()

    # The level-2 team gate waits on each event's own progress rows: A waits on
    # all four Team 1 members (all locked in A), B waits only on the user
    # (locked in B). A cross-event join would conflate the two lists.
    assert gate_a2["allowed"] is False
    assert len(gate_a2["waiting_on"]) == 4
    assert gate_b2["allowed"] is False
    assert len(gate_b2["waiting_on"]) == 1


def test_drafts_are_independent_content_and_version_per_event(world, client):
    """A draft save in A never touches B's draft row (content + version)."""
    ctx = world
    pc = flow_client(client, MULTI_EMAIL)
    payload_b = {"flags": [{"title": "Isolation event B draft flag", "description": "stays untouched"}]}
    _insert_draft(ctx["event_b"], ctx["multi_id"], 1, payload_b)

    first = pc.put("/v1/levels/1/draft", json={"payload": {"flags": [{"title": "Isolation event A draft flag"}]}})
    assert first.status_code == 200, first.text
    assert first.json()["version"] == 1
    second = pc.put(
        "/v1/levels/1/draft",
        json={"payload": {"flags": [{"title": "Isolation event A draft flag, revised"}]}, "version": 1},
    )
    assert second.status_code == 200, second.text
    assert second.json()["version"] == 2

    draft_a = _draft_row(ctx["event_a"], ctx["multi_id"], 1)
    draft_b = _draft_row(ctx["event_b"], ctx["multi_id"], 1)
    assert draft_a is not None and draft_a["version"] == 2
    assert draft_a["payload"]["flags"][0]["title"] == "Isolation event A draft flag, revised"
    assert draft_b is not None and draft_b["version"] == 1
    assert draft_b["payload"]["flags"][0]["title"] == "Isolation event B draft flag"

    # the read endpoint serves event A's draft (the D-2 resolution picks A)
    served = pc.get("/v1/levels/1/draft")
    assert served.status_code == 200, served.text
    assert served.json()["version"] == 2


def test_manual_submit_in_event_a_leaves_event_b_untouched(world, client):
    """A manual submit in A advances only A's rows; B's draft/pointer/status stay put."""
    ctx = world
    pc = flow_client(client, MULTI_EMAIL)
    payload_b = {"flags": [{"title": "Isolation event B draft flag", "description": "stays untouched"}]}
    _insert_draft(ctx["event_b"], ctx["multi_id"], 1, payload_b)
    with app_session() as s:
        flow.advance_pointer(s, ctx["event_b"], ctx["multi_id"], 1, "exec")
        flow.set_level_status(s, ctx["event_b"], ctx["multi_id"], 1, "in_progress")

    lock_repo(pc).raise_for_status()
    enter_workspace(pc, 1).raise_for_status()
    submitted = submit_empty(pc, 1)
    assert submitted.status_code == 202, submitted.text

    assert _pointer_position(ctx["event_a"], ctx["multi_id"]) == (2, "explain")
    assert _level_status(ctx["event_a"], ctx["multi_id"], 1) == "submitted"
    assert _level_status(ctx["event_a"], ctx["multi_id"], 2) == "locked"

    assert _pointer_position(ctx["event_b"], ctx["multi_id"]) == (1, "exec")
    assert _level_status(ctx["event_b"], ctx["multi_id"], 1) == "in_progress"
    assert _level_status(ctx["event_b"], ctx["multi_id"], 2) == "locked"
    draft_b = _draft_row(ctx["event_b"], ctx["multi_id"], 1)
    assert draft_b is not None and draft_b["version"] == 1
    assert draft_b["payload"]["flags"][0]["title"] == "Isolation event B draft flag"
    assert (
        _scalar(
            "SELECT count(*) FROM app.submissions WHERE author_id = CAST(:u AS uuid) AND event_id = CAST(:e AS uuid)",
            {"u": ctx["multi_id"], "e": ctx["event_b"]},
        )
        == 0
    )


def test_auto_submit_in_event_a_leaves_event_b_untouched(world, client):
    """The deadline auto-submit (stage-owned event authority) consumes A's draft
    only and leaves B's draft/pointer/status untouched."""
    ctx = world
    pc = flow_client(client, MULTI_EMAIL)
    lock_repo(pc).raise_for_status()
    payload_a = {
        "flags": [
            {
                "title": "Deadline report for the wrong row",
                "category": "logic",
                "description": "The handler uses the account identifier where the note identifier is required.",
                "evidence": "The request changed a different note than the one named in the URL.",
                "locations": [{"file_path": "http/routes/notes.js", "line_start": 40, "line_end": 42}],
            }
        ]
    }
    payload_b = {"flags": [{"title": "Isolation event B draft flag", "description": "stays untouched"}]}
    _insert_draft(ctx["event_a"], ctx["multi_id"], 1, payload_a)
    _insert_draft(ctx["event_b"], ctx["multi_id"], 1, payload_b)
    with app_session() as s:
        flow.set_level_status(s, ctx["event_b"], ctx["multi_id"], 1, "in_progress")
    _set_stage(
        ctx["event_a"],
        1,
        status="'ended'",
        ends_at="now() - interval '1 hour'",
        ended_at="now() - interval '1 hour'",
        results_published_at="NULL",
    )

    stage_a = _rows(
        "SELECT id, event_id, ordinal, ends_at, grace_seconds, config, status FROM app.stages "
        "WHERE event_id = CAST(:e AS uuid) AND kind = 'level' AND ordinal = 1",
        {"e": ctx["event_a"]},
    )[0]
    member_a = {
        "team_id": ctx["team_a"],
        "event_id": ctx["event_a"],
        "tenant_id": ctx["tenant_id"],
    }
    submission_id = auto_submit._auto_submit_one(member_a, ctx["multi_id"], 1, stage_a)

    assert submission_id not in (None, "missed")
    # A's draft was the one consumed
    assert (
        _scalar(
            "SELECT payload -> 'flags' -> 0 ->> 'title' FROM app.submissions WHERE id = CAST(:s AS uuid)",
            {"s": submission_id},
        )
        == "Deadline report for the wrong row"
    )
    assert _pointer_position(ctx["event_a"], ctx["multi_id"]) == (2, "explain")
    assert _level_status(ctx["event_a"], ctx["multi_id"], 1) == "auto_submitted"
    assert _level_status(ctx["event_a"], ctx["multi_id"], 2) == "locked"

    assert _pointer_position(ctx["event_b"], ctx["multi_id"]) == (1, "explain")
    assert _level_status(ctx["event_b"], ctx["multi_id"], 1) == "in_progress"
    draft_b = _draft_row(ctx["event_b"], ctx["multi_id"], 1)
    assert draft_b is not None and draft_b["version"] == 1
    assert draft_b["payload"]["flags"][0]["title"] == "Isolation event B draft flag"
    assert (
        _scalar(
            "SELECT count(*) FROM app.submissions WHERE author_id = CAST(:u AS uuid) AND event_id = CAST(:e AS uuid)",
            {"u": ctx["multi_id"], "e": ctx["event_b"]},
        )
        == 0
    )


def test_recovery_in_event_a_leaves_event_b_pointer_unchanged(world, client):
    """Recovering a missed level in A resets only A's pointer/status."""
    ctx = world
    pc = flow_client(client, MULTI_EMAIL)
    with app_session() as s:
        flow.advance_pointer(s, ctx["event_a"], ctx["multi_id"], 1, "exec")
        flow.advance_pointer(s, ctx["event_b"], ctx["multi_id"], 1, "exec")
        flow.set_level_status(s, ctx["event_a"], ctx["multi_id"], 1, "missed")
        flow.set_level_status(s, ctx["event_b"], ctx["multi_id"], 1, "missed")

    recovered = pc.post("/v1/levels/1/recover")
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["status"] == "available"

    assert _pointer_position(ctx["event_a"], ctx["multi_id"]) == (1, "explain")
    assert _level_status(ctx["event_a"], ctx["multi_id"], 1) == "available"
    # B's pointer stays where the fixture left it; a user-global pointer
    # UPDATE would have dragged B back to (1, explain) and flipped B's status.
    assert _pointer_position(ctx["event_b"], ctx["multi_id"]) == (1, "exec")
    assert _level_status(ctx["event_b"], ctx["multi_id"], 1) == "missed"
