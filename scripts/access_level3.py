#!/usr/bin/env python3
"""Put the local/dev stack into a state where participants can directly access Level 3.

What this does (idempotent):
- ensures the Fall Back event is LIVE
- marks readiness items as checked (dev convenience)
- makes "Level 3" the active stage with an open time window
- ends/locks other level stages so Level 3 is the one surfaced
- ensures every team has a challenge assignment for Level 3

Run (docker):
  docker exec -w /app/backend bug-hunt-hackathon-api-1 python /app/scripts/access_level3.py

Run (local, from backend/ with venv + DB env configured):
  cd backend && ../.venv/bin/python ../scripts/access_level3.py

Like scripts/import_teams_from_csv.py, this helper refuses to run unless
ENVIRONMENT=development and the database target is loopback. Pass
--allow-nonlocal to acknowledge a non-loopback target explicitly.
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

from app.config import settings  # noqa: E402
from app.db import app_session, uuid7  # noqa: E402
from sqlalchemy import text  # noqa: E402

LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1", "")


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Put the local/dev stack into the Level 3 access state.")
    ap.add_argument(
        "--allow-nonlocal",
        action="store_true",
        help="Acknowledge a non-loopback DB target (no accounts are created, so no password is needed)",
    )
    return ap.parse_args(argv)


def _require_local_dev_target(args: argparse.Namespace) -> None:
    """The same safety gate as scripts/import_teams_from_csv.py."""
    if settings.environment != "development":
        sys.exit("refusing: this helper is dev-only (requires ENVIRONMENT=development)")

    from sqlalchemy.engine import make_url

    host = make_url(settings.database_url_app).host or ""
    if host not in LOOPBACK_HOSTS and not args.allow_nonlocal:
        sys.exit(
            f"refusing: DB target is not loopback ({host}); this helper is for the local dev cluster. "
            "Pass --allow-nonlocal to override."
        )


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    _require_local_dev_target(args)

    now = datetime.now(UTC)
    with app_session() as s:
        event = (
            s.execute(text("SELECT id, name, status FROM app.events WHERE slug='fall-back-2026' LIMIT 1"))
            .mappings()
            .first()
        )
        if not event:
            raise SystemExit("Event fall-back-2026 not found. Run the seed first (python seed.py --reset).")
        event_id = str(event["id"])

        # 1) Readiness items checked (dev convenience; not for real event sign-off).
        s.execute(
            text(
                "UPDATE app.readiness_items SET state='checked', checked_at=:now, note=COALESCE(note,'') "
                "WHERE event_id = CAST(:e AS uuid) AND state <> 'checked'"
            ),
            {"now": now, "e": event_id},
        )

        # 2) Event -> live (direct status set for dev convenience).
        s.execute(
            text("UPDATE app.events SET status='live' WHERE id = CAST(:e AS uuid)"),
            {"e": event_id},
        )

        # 3) Locate Level 3 stage.
        level3 = (
            s.execute(
                text(
                    "SELECT id, name, status, ordinal FROM app.stages "
                    "WHERE event_id = CAST(:e AS uuid) AND (lower(name) LIKE '%level 3%' OR ordinal = 3) "
                    "ORDER BY CASE WHEN lower(name) LIKE '%level 3%' THEN 0 ELSE 1 END, ordinal DESC LIMIT 1"
                ),
                {"e": event_id},
            )
            .mappings()
            .first()
        )
        if not level3:
            raise SystemExit("No Level 3 stage found. Run the level-stage seed first.")
        level3_id = str(level3["id"])

        # 4) Make Level 3 active with an open window.
        s.execute(
            text(
                "UPDATE app.stages SET status='active', starts_at=:start, ends_at=:end, started_at=:start, grace_seconds=300 "
                "WHERE id = CAST(:s AS uuid)"
            ),
            {"s": level3_id, "start": now - timedelta(minutes=5), "end": now + timedelta(hours=3)},
        )

        # 5) Make sure other stages are not active (so Level 3 is the clear current stage).
        s.execute(
            text(
                "UPDATE app.stages SET status = CASE "
                "  WHEN ordinal < :ord THEN 'ended' "
                "  WHEN ordinal > :ord AND status = 'active' THEN 'released' "
                "  ELSE status END "
                "WHERE event_id = CAST(:e AS uuid) AND id <> CAST(:s AS uuid) AND lower(name) LIKE 'level %'"
            ),
            {"e": event_id, "s": level3_id, "ord": int(level3["ordinal"])},
        )

        # 6) Ensure a Level 3 challenge assignment exists for every team.
        # Resolve the challenge version from the team's locked repository
        # choice (the same source repo-lock and submissions use), falling back
        # to the event's default Option A repo option. Never copy an arbitrary
        # assignment's challenge_version_id: assignments can belong to other
        # stages or other teams' repository choices.
        default_challenge = s.execute(
            text(
                "SELECT challenge_version_id FROM app.repo_options "
                "WHERE event_id = CAST(:e AS uuid) AND option_key = 'A'"
            ),
            {"e": event_id},
        ).scalar()
        teams = (
            s.execute(
                text(
                    "SELECT t.id, t.name, c.challenge_version_id "
                    "FROM app.teams t LEFT JOIN app.team_repo_choices c ON c.team_id = t.id "
                    "WHERE t.event_id = CAST(:e AS uuid) ORDER BY t.name"
                ),
                {"e": event_id},
            )
            .mappings()
            .all()
        )
        for team in teams:
            challenge_id = str(team["challenge_version_id"] or default_challenge or "")
            if not challenge_id:
                raise SystemExit("No repository option resolved for Level 3. Run the seed first.")
            existing = s.execute(
                text(
                    "SELECT id FROM app.assignments WHERE stage_id=CAST(:s AS uuid) AND team_id=CAST(:t AS uuid) LIMIT 1"
                ),
                {"s": level3_id, "t": str(team["id"])},
            ).first()
            if existing is not None:
                s.execute(
                    text("UPDATE app.assignments SET challenge_version_id=CAST(:c AS uuid) WHERE id=CAST(:a AS uuid)"),
                    {"c": challenge_id, "a": str(existing[0])},
                )
            else:
                s.execute(
                    text(
                        "INSERT INTO app.assignments (id, event_id, stage_id, challenge_version_id, team_id) "
                        "VALUES (CAST(:id AS uuid), CAST(:e AS uuid), CAST(:s AS uuid), CAST(:c AS uuid), CAST(:t AS uuid))"
                    ),
                    {"id": str(uuid7()), "e": event_id, "s": level3_id, "c": challenge_id, "t": str(team["id"])},
                )

        # 7) Report.
        stages = (
            s.execute(
                text(
                    "SELECT name, ordinal, status, starts_at, ends_at FROM app.stages "
                    "WHERE event_id = CAST(:e AS uuid) ORDER BY ordinal, name"
                ),
                {"e": event_id},
            )
            .mappings()
            .all()
        )
        users = (
            s.execute(
                text(
                    "SELECT email, role FROM app.users WHERE tenant_id = (SELECT tenant_id FROM app.events WHERE id=CAST(:e AS uuid)) "
                    "AND role IN ('participant','organizer','admin') ORDER BY role, email"
                ),
                {"e": event_id},
            )
            .mappings()
            .all()
        )

    print("=== Level 3 access ready ===")
    print(f"Event: {event['name']} ({event['status']} -> live)")
    print(f"Active stage: {level3['name']} (id={level3_id})")
    print("Stages:")
    for st in stages:
        print(f"  - [{st['ordinal']}] {st['name']}: {st['status']} ({st['starts_at']} -> {st['ends_at']})")
    print("Demo logins (password: Dev-only!Passw0rd!):")
    for u in users:
        print(f"  - {u['role']}: {u['email']}")
    print("Frontend: http://localhost:5173")
    print("Backend:  http://localhost:8100")


if __name__ == "__main__":
    main()
