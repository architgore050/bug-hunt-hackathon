"""Tests for scripts/access_level3.py.

The helper must keep the dev-only safety gate of the CSV import helper and
must resolve a Level 3 assignment's challenge version from the team's locked
repository choice (or the event default), never from an arbitrary assignment.
"""

from __future__ import annotations

import importlib.util
import pathlib

import pytest
from sqlalchemy import text

from app.config import settings
from app.db import app_session, uuid7

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
SCRIPT = REPO_ROOT / "scripts" / "access_level3.py"


def _load_level3_script():
    spec = importlib.util.spec_from_file_location("access_level3", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _event_and_level3(s):
    event_id = s.execute(text("SELECT id FROM app.events WHERE slug = 'fall-back-2026'")).scalar_one()
    level3_id = s.execute(
        text("SELECT id FROM app.stages WHERE event_id = CAST(:e AS uuid) AND ordinal = 3"),
        {"e": str(event_id)},
    ).scalar_one()
    return str(event_id), str(level3_id)


def test_refuses_outside_development(monkeypatch):
    module = _load_level3_script()
    monkeypatch.setattr(settings, "environment", "production")
    with pytest.raises(SystemExit, match="dev-only"):
        module.main([])


def test_refuses_nonlocal_db_without_acknowledgement(monkeypatch):
    module = _load_level3_script()
    monkeypatch.setattr(settings, "database_url_app", "postgresql+psycopg://user@10.20.30.40:5432/bughunt")
    with pytest.raises(SystemExit, match="not loopback"):
        module.main([])


def test_level3_assignments_follow_repo_choice_not_an_arbitrary_assignment(seeded_db):
    module = _load_level3_script()
    module.main([])

    with app_session() as s:
        event_id, level3_id = _event_and_level3(s)
        default_a = s.execute(
            text(
                "SELECT challenge_version_id FROM app.repo_options "
                "WHERE event_id = CAST(:e AS uuid) AND option_key = 'A'"
            ),
            {"e": event_id},
        ).scalar_one()
        option_b = s.execute(
            text(
                "SELECT challenge_version_id FROM app.repo_options "
                "WHERE event_id = CAST(:e AS uuid) AND option_key = 'B'"
            ),
            {"e": event_id},
        ).scalar_one()
        assigned = {
            str(team_id): challenge_id
            for team_id, challenge_id in s.execute(
                text("SELECT team_id, challenge_version_id FROM app.assignments WHERE stage_id = CAST(:s AS uuid)"),
                {"s": level3_id},
            ).all()
        }
        teams = [
            str(team_id)
            for team_id in s.execute(
                text("SELECT id FROM app.teams WHERE event_id = CAST(:e AS uuid)"), {"e": event_id}
            ).scalars()
        ]
        assert len(assigned) == len(teams)
        assert set(assigned.values()) == {default_a}, "without a lock every team gets the default Option A version"

        # Lock one team to Option B and rerun: only that team's Level 3
        # assignment moves, and it moves to the team's own choice.
        locked_team = teams[0]
        s.execute(
            text(
                "INSERT INTO app.team_repo_choices (id, event_id, team_id, option_key, challenge_version_id) "
                "VALUES (CAST(:i AS uuid), CAST(:e AS uuid), CAST(:t AS uuid), 'B', CAST(:c AS uuid))"
            ),
            {"i": str(uuid7()), "e": event_id, "t": locked_team, "c": str(option_b)},
        )
        s.commit()

    module.main([])

    with app_session() as s:
        _event_id, level3_id = _event_and_level3(s)
        assigned = {
            str(team_id): challenge_id
            for team_id, challenge_id in s.execute(
                text("SELECT team_id, challenge_version_id FROM app.assignments WHERE stage_id = CAST(:s AS uuid)"),
                {"s": level3_id},
            ).all()
        }
    assert str(assigned[locked_team]) == str(option_b)
    assert all(str(cv) == str(default_a) for team, cv in assigned.items() if team != locked_team)
