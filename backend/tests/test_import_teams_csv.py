"""Regression tests for scripts/import_teams_from_csv.py.

The import helper used to iterate ``for _m, email in planned`` while its body
still read ``m`` from an earlier loop, so every membership was written with the
LAST CSV member's team and lead flag. The roster helper is pinned without a
database; the membership test runs the real import against the seeded test DB.
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys

import pytest
from app.db import app_session
from sqlalchemy import text

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
SCRIPT = REPO_ROOT / "scripts" / "import_teams_from_csv.py"

CSV_TEXT = (
    "TEAM,ROLE,MEMBER NAME,REGISTRATION NO.\n"
    "Alpha,Team Leader,Alice,1001\n"
    "Alpha,Member,Bob,1002\n"
    "Beta,Team Leader,Carol,1003\n"
    "Beta,Member,Dave,1004\n"
)


def _load_import_script():
    name = "import_teams_from_csv"
    spec = importlib.util.spec_from_file_location(name, SCRIPT)
    module = importlib.util.module_from_spec(spec)
    # Dataclasses resolve annotations through sys.modules[cls.__module__].
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def csv_path(tmp_path: pathlib.Path) -> pathlib.Path:
    path = tmp_path / "attendance.csv"
    path.write_text(CSV_TEXT, encoding="utf-8")
    return path


def test_roster_line_lists_only_that_teams_members(csv_path):
    module = _load_import_script()
    members = module.parse_csv(csv_path)
    planned = [(member, f"member{index}@example.com") for index, member in enumerate(members, start=1)]

    by_team = {}
    for member, email in planned:
        by_team.setdefault(member.team_name, []).append((member, email))
    alpha = module.format_team_roster(by_team["Alpha"])
    beta = module.format_team_roster(by_team["Beta"])

    assert "LEAD Alice (1001, member1@example.com)" in alpha
    assert "Bob (1002, member2@example.com)" in alpha
    assert "Carol" not in alpha and "Dave" not in alpha
    assert "LEAD Carol (1003, member3@example.com)" in beta
    assert "Dave (1004, member4@example.com)" in beta
    assert "Alice" not in beta and "Bob" not in beta


def test_import_writes_each_members_own_team_and_lead_flag(seeded_db, csv_path, monkeypatch, capsys):
    module = _load_import_script()
    monkeypatch.setattr(sys, "argv", ["import_teams_from_csv.py", "--csv", str(csv_path)])

    module.main()

    printed = capsys.readouterr().out
    assert "- Alpha: LEAD Alice" in printed
    assert "- Beta: LEAD Carol" in printed

    with app_session() as s:
        rows = (
            s.execute(
                text(
                    "SELECT t.name AS team, u.name AS member, tm.is_lead "
                    "FROM app.team_members tm "
                    "JOIN app.teams t ON t.id = tm.team_id "
                    "JOIN app.users u ON u.id = tm.user_id "
                    "WHERE u.registration_id IN ('1001', '1002', '1003', '1004')"
                )
            )
            .mappings()
            .all()
        )

    got = {row["member"]: (row["team"], bool(row["is_lead"])) for row in rows}
    assert got == {
        "Alice": ("Alpha", True),
        "Bob": ("Alpha", False),
        "Carol": ("Beta", True),
        "Dave": ("Beta", False),
    }
