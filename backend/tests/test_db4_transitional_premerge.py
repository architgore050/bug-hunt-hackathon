"""DB-4 pre-merge transitional semantics (PLAN §7 test 2b — the F1 window).

Today's schema (pre-0025) keys participant state per USER: participant_pointers
UNIQUE(user_id), participant_progress UNIQUE(user_id, level_no), level_drafts
UNIQUE(author_id, level_no). app.team_members is only UNIQUE(team_id, user_id),
so a user may legally hold memberships in TWO events of one tenant. After the
Wave-2 merge (event-scoped flow predicates + the D-2 deterministic membership
pick), a multi-membership user whose rows exist only in event A resolves to the
live/newest event B and hits the documented transitional outcomes — a
DETERMINISTIC 4xx, never a 500 (PLAN §6 modes 1 and 3):

* mount/init routes -> FlowError NOT_FOUND (the init re-read stays empty under
  the old user-global keys, so init_participant_flow raises instead of
  asserting);
* draft save -> the pointer gate (LEVEL_NOT_OPEN family) fires before any
  draft INSERT;
* submit paths -> the same init gate.

The bounded window ends when Archit's 0025 event-scoped keys land (PR #93);
then the two-event rows become legal and this file is retired or folded into
test_db4_multi_event_isolation.py (PLAN §7 test 2), which is key-gated on those
constraints. CI fixtures are single-event, so this file is the only pre-merge
guard for the window (PLAN_REVIEW F1).

Fixture shape: the seeded "Fall Back" event is event A (driven live by
go_live); event B is inserted directly via SQL in the same tenant — live, with
a strictly newer created_at so the D-2 ordering deterministically resolves to
it — together with its own team whose sole member is the multi-membership
user. That user's rows exist only in event A (seed init + progress, plus a
fixture-inserted level-1 draft). Event B's stages are created 'draft' so any
route that somehow got past the init gate would still answer 4xx, never a 500
from missing configuration.
"""

from __future__ import annotations

import json
import os
import uuid

import pytest
from app.db import app_session
from flow_helpers import flow_client, go_live
from sqlalchemy import text


def _event_scoped_keys_present() -> bool:
    """True when Archit's 0025 event-scoped uniqueness keys are live.

    These tests guard the pre-merge window (old per-user keys). The moment the
    event-scoped keys land, that window closes and this file retires: the
    multi-membership behaviors it pins (deterministic 4xx from swallowed
    inserts) are superseded by fully independent per-event rows, proven by
    test_db4_multi_event_isolation.py instead.
    """
    # Conftest-consistent resolution: DATABASE_URL_ADMIN (set by conftest to the
    # actual PGPORT/TEST_DB of the run) first; only as a dead-default fallback
    # mirror conftest's shape (127.0.0.1:$PGPORT/$TEST_DB with its defaults).
    port = os.environ.get("PGPORT", "5434")
    test_db = os.environ.get("TEST_DB", "bughunt_test")
    dsn = (os.environ.get("DATABASE_URL_ADMIN") or f"postgresql://pgadmin@127.0.0.1:{port}/{test_db}").replace(
        "+psycopg", ""
    )
    import psycopg

    try:
        with psycopg.connect(dsn) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT count(*) = 3 FROM pg_constraint WHERE conname IN ("
                "'ux_participant_pointers_event_user',"
                "'ux_participant_progress_event_user_level',"
                "'ux_level_drafts_event_author_level')"
            )
            return bool(cur.fetchone()[0])
    except (psycopg.OperationalError, OSError):  # DB unreachable: treat as old keys
        return False


if _event_scoped_keys_present():
    pytest.skip(
        "pre-merge transitional window closed: Archit's 0025 event-scoped keys are live "
        "(covered instead by test_db4_multi_event_isolation.py)",
        allow_module_level=True,
    )

MULTI_EMAIL = "p1.team1@example.com"
CONTROL_EMAIL = "p2.team1@example.com"


def _scalar(stmt: str, params: dict):
    with app_session() as s:
        return s.execute(text(stmt), params).scalar_one()


def _rows(stmt: str, params: dict) -> list[dict]:
    with app_session() as s:
        return [dict(r) for r in s.execute(text(stmt), params).mappings().all()]


@pytest.fixture()
def two_events(client):
    """Build the transitional world and return its context dict."""
    # Event A must be driven live BEFORE event B exists: go_live (and the admin
    # helpers) pick events[0] = newest by created_at, which would be B after
    # the insert below.
    event_a = go_live(client)
    event_b = str(uuid.uuid4())
    team_b = str(uuid.uuid4())
    slug = f"db4-transitional-{uuid.uuid4().hex[:12]}"
    with app_session() as s:
        tenant_id = str(
            s.execute(text("SELECT tenant_id FROM app.events WHERE id = CAST(:e AS uuid)"), {"e": event_a}).scalar_one()
        )
        multi_id = str(s.execute(text("SELECT id FROM app.users WHERE email = :m"), {"m": MULTI_EMAIL}).scalar_one())
        # Event B: same tenant, live, strictly newer than the seeded event so
        # the D-2 membership ordering deterministically resolves to it.
        s.execute(
            text(
                "INSERT INTO app.events (id, tenant_id, slug, name, status, timezone, duration_minutes, "
                "rules_version, config, created_at) VALUES (CAST(:id AS uuid), CAST(:t AS uuid), :slug, "
                "'DB-4 Transitional Event B', 'live', 'UTC', 120, 1, CAST(:cfg AS jsonb), "
                "now() + interval '1 minute')"
            ),
            {"id": event_b, "t": tenant_id, "slug": slug, "cfg": json.dumps({})},
        )
        for ordinal in range(1, 5):
            s.execute(
                text(
                    "INSERT INTO app.stages (id, event_id, name, kind, ordinal, status, config) "
                    "VALUES (CAST(:id AS uuid), CAST(:e AS uuid), :name, 'level', :ordinal, 'draft', "
                    "CAST(:cfg AS jsonb))"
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
                "VALUES (CAST(:id AS uuid), CAST(:t AS uuid), CAST(:u AS uuid), false)"
            ),
            {"id": str(uuid.uuid4()), "t": team_b, "u": multi_id},
        )
        # The multi-membership user's only participant rows live in event A:
        # pointer + 4 progress rows were created by the seed's init; add the
        # level-1 draft row so the rows-only-in-A shape covers drafts too.
        s.execute(
            text(
                "INSERT INTO app.level_drafts (id, author_id, event_id, level_no, payload, version) "
                "VALUES (CAST(:id AS uuid), CAST(:u AS uuid), CAST(:e AS uuid), 1, CAST(:p AS jsonb), 1)"
            ),
            {"id": str(uuid.uuid4()), "u": multi_id, "e": event_a, "p": json.dumps({"flags": []})},
        )

    # Fixture sanity: the D-2 ordered membership pick (parity mirror of
    # levels.py _member) deterministically resolves the multi-membership user
    # to the live/newest event B, and they hold exactly two memberships.
    resolved = _scalar(
        "SELECT t.event_id FROM app.team_members tm JOIN app.teams t ON t.id = tm.team_id "
        "JOIN app.events e ON e.id = t.event_id "
        "WHERE tm.user_id = CAST(:u AS uuid) AND e.tenant_id = CAST(:tid AS uuid) "
        "ORDER BY (e.status = 'live') DESC, e.created_at DESC, t.event_id, tm.team_id LIMIT 1",
        {"u": multi_id, "tid": tenant_id},
    )
    assert str(resolved) == event_b
    assert (
        _scalar(
            "SELECT count(*) FROM app.team_members tm JOIN app.teams t ON t.id = tm.team_id "
            "WHERE tm.user_id = (SELECT id FROM app.users WHERE email = :m)",
            {"m": MULTI_EMAIL},
        )
        == 2
    )
    control_id = str(_scalar("SELECT id FROM app.users WHERE email = :c", {"c": CONTROL_EMAIL}))
    return {
        "event_a": event_a,
        "event_b": event_b,
        "tenant_id": tenant_id,
        "multi_id": multi_id,
        "control_id": control_id,
    }


def _participant_state(user_id: str, event_id: str) -> dict:
    """A comparable snapshot of one user's three-table rows in one event."""
    return {
        "pointer": _rows(
            "SELECT level_no, node, updated_at FROM app.participant_pointers "
            "WHERE user_id = CAST(:u AS uuid) AND event_id = CAST(:e AS uuid)",
            {"u": user_id, "e": event_id},
        ),
        "progress": _rows(
            "SELECT level_no, status, submission_id, submitted_at, updated_at FROM app.participant_progress "
            "WHERE user_id = CAST(:u AS uuid) AND event_id = CAST(:e AS uuid) ORDER BY level_no",
            {"u": user_id, "e": event_id},
        ),
        "drafts": _rows(
            "SELECT level_no, payload, version, updated_at FROM app.level_drafts "
            "WHERE author_id = CAST(:u AS uuid) AND event_id = CAST(:e AS uuid) ORDER BY level_no",
            {"u": user_id, "e": event_id},
        ),
    }


def test_single_event_user_keeps_normal_mount_and_draft_save(client, two_events):
    """(i) a control user with one membership is served exactly as before.

    The second event's presence in the tenant changes nothing for a
    single-membership user: mount answers 200 with the level catalog, the
    pointer sits at level 1 explain, and a first draft save returns version 1.
    """
    control = flow_client(client, CONTROL_EMAIL)

    levels = control.get("/v1/levels")
    assert levels.status_code == 200, levels.text
    assert [lvl["level_no"] for lvl in levels.json()["levels"]] == [1, 2, 3, 4]

    saved = control.put("/v1/levels/1/draft", json={"payload": {"flags": []}})
    assert saved.status_code == 200, saved.text
    assert saved.json()["version"] == 1

    progress = control.get("/v1/progress")
    assert progress.status_code == 200, progress.text
    assert progress.json()["pointer"] == {"level_no": 1, "node": "explain"}


def test_multi_membership_user_gets_deterministic_4xx_never_500(client, two_events):
    """(ii) the transitional outcomes on mount/init, draft save and submit.

    Membership resolves to live/newest event B while the user's rows exist only
    in event A, so every mount/init path hits the init gate (FlowError
    NOT_FOUND), the draft save hits the pointer gate (LEVEL_NOT_OPEN family),
    and the submit path dies at the same init gate — deterministic 4xx, never
    a 500 (PLAN §6 modes 1/3 + §5 mitigations).
    """
    multi = flow_client(client, MULTI_EMAIL)

    mount = multi.get("/v1/levels")
    assert mount.status_code == 404, mount.text
    assert mount.json()["error"]["code"] == "NOT_FOUND"

    progress = multi.get("/v1/progress")
    assert progress.status_code == 404, progress.text
    assert progress.json()["error"]["code"] == "NOT_FOUND"

    draft_save = multi.put("/v1/levels/1/draft", json={"payload": {"flags": []}})
    assert draft_save.status_code == 409, draft_save.text
    assert draft_save.json()["error"]["code"] == "LEVEL_NOT_OPEN"

    submit = multi.post(
        "/v1/levels/1/submit",
        json={"flags": [], "confirm_empty": True},
        headers={"Idempotency-Key": f"db4-submit-{uuid.uuid4()}"},
    )
    assert submit.status_code == 404, submit.text
    assert submit.json()["error"]["code"] == "NOT_FOUND"

    for response in (mount, progress, draft_save, submit):
        assert response.status_code < 500, response.text


def test_event_a_rows_untouched_by_the_multi_membership_4xx_paths(client, two_events):
    """(iii) the deterministic failures mutate nothing, anywhere.

    The multi-membership user's event-A rows (init + progress + draft) and the
    control single-event user's rows are byte-identical before and after the
    4xx storm, and no participant rows materialize in event B for the
    multi-membership user (the swallowed ON CONFLICT DO NOTHING inserts must
    leave no trace — under the old keys they cannot exist).
    """
    world = two_events
    control = flow_client(client, CONTROL_EMAIL)
    multi = flow_client(client, MULTI_EMAIL)
    # the control user works normally in the same window
    assert control.put("/v1/levels/1/draft", json={"payload": {"flags": []}}).status_code == 200

    before_multi_a = _participant_state(world["multi_id"], world["event_a"])
    before_control_a = _participant_state(world["control_id"], world["event_a"])
    assert before_multi_a["pointer"] and before_multi_a["progress"] and before_multi_a["drafts"]

    for response in (
        multi.get("/v1/levels"),
        multi.get("/v1/progress"),
        multi.put("/v1/levels/1/draft", json={"payload": {"flags": []}}),
        multi.post(
            "/v1/levels/1/submit",
            json={"flags": [], "confirm_empty": True},
            headers={"Idempotency-Key": f"db4-submit-{uuid.uuid4()}"},
        ),
    ):
        assert response.status_code < 500, response.text

    assert _participant_state(world["multi_id"], world["event_a"]) == before_multi_a
    assert _participant_state(world["control_id"], world["event_a"]) == before_control_a
    for table, column in (
        ("app.participant_pointers", "user_id"),
        ("app.participant_progress", "user_id"),
        ("app.level_drafts", "author_id"),
    ):
        assert (
            _scalar(
                f"SELECT count(*) FROM {table} WHERE {column} = CAST(:u AS uuid) AND event_id = CAST(:e AS uuid)",
                {"u": world["multi_id"], "e": world["event_b"]},
            )
            == 0
        ), f"no {table} row may exist for the multi-membership user in event B under the old keys"


def test_mixed_rows_draft_save_gets_deterministic_4xx_never_500(client, two_events):
    """PLAN §6 mode 3, mixed-rows shape: pointer row in event B + draft row in event A.

    The old keys allow exactly that combination (pointer is UNIQUE(user_id) —
    one row, moved to B; the draft still conflicts on the old
    (author_id, level_no) key from A). The swallowed INSERT falls through to the
    event-scoped FOR UPDATE, which finds no row for event B — the deterministic
    4xx mitigation (NOT_FOUND) instead of INTERNAL_ERROR/500 — and event A's
    draft stays byte-identical.
    """
    world = two_events
    multi = flow_client(client, MULTI_EMAIL)

    before_draft_a = _rows(
        "SELECT level_no, payload, version, updated_at FROM app.level_drafts "
        "WHERE author_id = CAST(:u AS uuid) AND event_id = CAST(:e AS uuid) ORDER BY level_no",
        {"u": world["multi_id"], "e": world["event_a"]},
    )
    assert before_draft_a, "fixture keeps the draft row in event A"

    # Mixed-rows state: the single pointer row (old key = one row per user)
    # moves to event B while the draft stays in event A.
    with app_session() as s:
        s.execute(
            text("UPDATE app.participant_pointers SET event_id = CAST(:eb AS uuid) WHERE user_id = CAST(:u AS uuid)"),
            {"eb": world["event_b"], "u": world["multi_id"]},
        )
    # Fixture sanity: the pointer now sits in event B at L1 explain, so the
    # put_level_draft pointer gate passes and the failure happens later, at
    # the swallowed-insert/empty-FOR-UPDATE branch (levels.py mixed-rows mode).
    assert (
        _scalar(
            "SELECT level_no FROM app.participant_pointers WHERE user_id = CAST(:u AS uuid)",
            {"u": world["multi_id"]},
        )
        == 1
    )

    draft_save = multi.put("/v1/levels/1/draft", json={"payload": {"flags": ["never-written"]}})
    assert draft_save.status_code == 404, draft_save.text
    assert draft_save.json()["error"]["code"] == "NOT_FOUND"
    assert draft_save.status_code < 500

    # Event A's draft is untouched: content, version and timestamp identical.
    assert (
        _rows(
            "SELECT level_no, payload, version, updated_at FROM app.level_drafts "
            "WHERE author_id = CAST(:u AS uuid) AND event_id = CAST(:e AS uuid) ORDER BY level_no",
            {"u": world["multi_id"], "e": world["event_a"]},
        )
        == before_draft_a
    )
    # And no draft materialized in event B for this author under the old keys.
    assert (
        _scalar(
            "SELECT count(*) FROM app.level_drafts WHERE author_id = CAST(:u AS uuid) AND event_id = CAST(:e AS uuid)",
            {"u": world["multi_id"], "e": world["event_b"]},
        )
        == 0
    )
