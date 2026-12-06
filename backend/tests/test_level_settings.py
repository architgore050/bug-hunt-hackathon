"""Per-event level enablement and bounded practice-runner policy.

Levels 3 and 4 ship OFF: the event runs Levels 1 and 2 unless an organizer
enables a later level. The flow is linear, so the active levels are the
contiguous prefix of enabled levels. Both policies live in the event config
JSON and are read server-side (level_settings).
"""

from __future__ import annotations

import json

from app import level_settings
from flow_helpers import (
    TEAM1,
    advance_team,
    db_exec,
    flow_client,
    go_live,
    levels_view,
    lock_repo,
    organizer_client,
)


def _set_levels(enabled: dict[int, bool]) -> None:
    db_exec(
        "UPDATE app.events SET config = jsonb_set(config, '{levels,enabled}', CAST(:v AS jsonb))",
        {"v": json.dumps({str(k): v for k, v in enabled.items()})},
    )


def test_defaults_disable_levels_three_and_four():
    assert level_settings.levels_enabled(None) == {1: True, 2: True, 3: False, 4: False}
    assert level_settings.active_level_numbers(None) == [1, 2]
    assert level_settings.level_enabled({}, 3) is False
    assert level_settings.last_active_level(None) == 2


def test_enabled_levels_are_a_contiguous_prefix():
    cfg = {"levels": {"enabled": {"1": True, "2": True, "3": False, "4": True}}}
    assert level_settings.active_level_numbers(cfg) == [1, 2]
    cfg3 = {"levels": {"enabled": {"1": True, "2": True, "3": True, "4": False}}}
    assert level_settings.active_level_numbers(cfg3) == [1, 2, 3]


def test_level_one_cannot_be_disabled():
    cfg = {"levels": {"enabled": {"1": False, "2": True}}}
    assert level_settings.levels_enabled(cfg)[1] is True
    assert level_settings.validate_levels_config(cfg)


def test_execution_policy_defaults_and_bounds():
    assert level_settings.execution_policy(None) == (False, 3)
    assert level_settings.execution_allowed({}, 3) is False
    cfg = {"execution": {"practice_enabled": True, "min_level": 2}}
    assert level_settings.execution_policy(cfg) == (True, 2)
    assert level_settings.execution_allowed(cfg, 2) is True
    assert level_settings.execution_allowed(cfg, 1) is False
    # Level 1 can never be configured into a terminal.
    assert level_settings.execution_policy({"execution": {"min_level": 1}})[1] == 3
    assert level_settings.validate_execution_config({"execution": {"min_level": 1}})


def test_execution_free_form_is_fail_closed_and_validated():
    assert level_settings.execution_free_form(None) is False
    assert level_settings.execution_free_form({}) is False
    assert level_settings.execution_free_form({"execution": {"free_form": True}}) is True
    # Anything but a real bool is OFF, never truthy-coerced.
    assert level_settings.execution_free_form({"execution": {"free_form": "true"}}) is False
    assert level_settings.execution_free_form({"execution": {"free_form": 1}}) is False
    assert level_settings.validate_execution_config({"execution": {"free_form": True}}) == []
    assert level_settings.validate_execution_config({"execution": {"free_form": "yes"}})


def test_levels_list_hides_disabled_levels_and_gate_refuses(client):
    go_live(client)
    _set_levels({1: True, 2: True, 3: False, 4: False})
    pc = flow_client(client, TEAM1[0])
    lock_repo(pc).raise_for_status()
    payload = levels_view(pc)
    assert [row["level_no"] for row in payload["levels"]] == [1, 2]
    assert payload["levels_enabled"] == {"1": True, "2": True, "3": False, "4": False}
    gate = pc.get("/v1/levels/3/gate")
    assert gate.status_code == 409
    assert gate.json()["error"]["code"] == "LEVEL_DISABLED"
    workspace = pc.get("/v1/levels/3/workspace")
    assert workspace.status_code == 409
    assert workspace.json()["error"]["code"] == "LEVEL_DISABLED"


def test_flow_finishes_after_the_last_enabled_level(client):
    go_live(client)
    _set_levels({1: True, 2: True, 3: False, 4: False})
    advance_team(client, TEAM1, upto_level=2)
    pc = flow_client(client, TEAM1[0])
    payload = levels_view(pc)
    assert payload["pointer"] == {"level_no": 2, "node": "done"}
    assert [row["level_no"] for row in payload["levels"]] == [1, 2]
    progress = pc.get("/v1/progress").json()
    assert progress["pointer"] == {"level_no": 2, "node": "done"}
    assert [row["level_no"] for row in progress["levels"]] == [1, 2]


def test_config_endpoint_validates_level_settings(client):
    go_live(client)
    oc = organizer_client(client)
    event_id = oc.get("/v1/admin/events").json()["events"][0]["id"]
    base = oc.get(f"/v1/admin/events/{event_id}/config/revisions").json()["current_config"]
    bad = {**base, "levels": {"enabled": {"1": True, "3": "yes"}}}
    r = oc.post(
        f"/v1/admin/events/{event_id}/config",
        json={"config": bad, "reason": "test invalid level settings"},
    )
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_seed_event_schedule_is_the_published_windows(monkeypatch):
    """A fresh event-day seed produces the Fall Back schedule; the test suite's
    synthetic mode stays clock-independent."""
    from datetime import UTC, datetime

    import seed

    moment = datetime(2026, 12, 6, 10, 0, tzinfo=UTC)  # 15:30 IST
    monkeypatch.setenv("SEED_EVENT_SCHEDULE", "event")
    windows = seed.level_windows(moment)
    assert windows[1][0] == "active"
    assert windows[1][1].astimezone(seed.IST).strftime("%H:%M") == "16:15"
    assert windows[1][2].astimezone(seed.IST).strftime("%H:%M") == "16:45"
    assert windows[2][0] == "armed"
    assert windows[2][1].astimezone(seed.IST).strftime("%H:%M") == "16:45"
    assert windows[2][2].astimezone(seed.IST).strftime("%H:%M") == "17:45"
    assert windows[3][0] == windows[4][0] == "draft"
    monkeypatch.setenv("SEED_EVENT_SCHEDULE", "synthetic")
    assert seed.level_windows(moment) == seed.LEVEL_WINDOWS


def test_seed_levels_enabled_override(monkeypatch):
    """The seeded event runs the shipped two levels unless SEED_LEVELS_ENABLED
    opts into more (the live-stack journeys set 1,2,3,4). Level 1 is always on."""
    import seed

    # The suite's seeded_db fixture flips the module-level EVENT_CONFIG to all
    # four levels for the other suites; pin the shipped default here.
    monkeypatch.setattr(seed, "EVENT_CONFIG", {"levels": {"enabled": {"1": True, "2": True, "3": False, "4": False}}})
    monkeypatch.delenv("SEED_LEVELS_ENABLED", raising=False)
    assert seed.seeded_event_config()["levels"]["enabled"] == {"1": True, "2": True, "3": False, "4": False}
    monkeypatch.setenv("SEED_LEVELS_ENABLED", "1,2,3,4")
    assert seed.seeded_event_config()["levels"]["enabled"] == {"1": True, "2": True, "3": True, "4": True}
    # An invalid/partial list never disables Level 1 and ignores non-numbers.
    monkeypatch.setenv("SEED_LEVELS_ENABLED", "3,four")
    assert seed.seeded_event_config()["levels"]["enabled"] == {"1": True, "2": False, "3": True, "4": False}
