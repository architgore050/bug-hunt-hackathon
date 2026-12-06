#!/usr/bin/env python3
"""Import teams and participants from a Fall Back desk attendance CSV.

Creates one team per CSV team block and one participant account per member.
Leader rows (ROLE "Team Leader") become team leads. The registration number
from the CSV is stored on the user record, used to generate a deterministic
login email, and used as the default account password.

This is a dev/operator helper. It refuses to run unless ENVIRONMENT=development
and the database targets a loopback host, the same safety gate used by
scripts/add_dev_account.py.

Usage (from the repo root, after the backend is seeded):
  env -u PYTHONPATH backend/.venv/bin/python scripts/import_teams_from_csv.py \
      --csv /home/devansh/Downloads/Fall_Back_Desk_Attendance.csv

Options:
  --csv PATH            CSV file to import (required)
  --event-id UUID       target event id (default: latest event)
  --password PASS       override password for all created accounts (default: each user's normalized registration number)
  --dry-run             parse and report actions without writing to the DB
  --allow-nonlocal      acknowledge a non-loopback target; requires --password
"""

from __future__ import annotations

import argparse
import csv
import re
import secrets
import sys
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND = REPO_ROOT / "backend"
sys.path.insert(0, str(BACKEND))

from app.config import settings  # noqa: E402
from app.db import uuid7  # noqa: E402
from sqlalchemy import text  # noqa: E402

EMAIL_DOMAIN = "participants.fallback.local"


@dataclass
class MemberRow:
    team_name: str
    role: str
    name: str
    registration_no: str
    is_lead: bool


def _slug(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    return cleaned or "member"


def _normalize_regno(value: str) -> str:
    raw = (value or "").strip()
    # Excel sometimes turns numeric-looking IDs into floats like "272.0".
    if re.fullmatch(r"\d+\.0+", raw):
        raw = raw.split(".", 1)[0]
    return raw


def _email_for(registration_no: str, name: str, fallback_index: int) -> str:
    base = _slug(registration_no) if registration_no else _slug(name)
    if not registration_no:
        base = f"{base}-{fallback_index}"
    return f"{base}@{EMAIL_DOMAIN}"


def format_team_roster(planned: list[tuple[MemberRow, str]]) -> str:
    """One dry-run roster line, built from one team's planned members.

    Each planned entry is paired with its own member row; never read a loop
    variable left over from an earlier loop.
    """
    parts = []
    for member, email in planned:
        tag = "LEAD " if member.is_lead else ""
        reg = member.registration_no or "-"
        parts.append(f"{tag}{member.name} ({reg}, {email})")
    return "; ".join(parts)


def parse_csv(path: Path) -> list[MemberRow]:
    rows: list[MemberRow] = []
    with path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        required = {"TEAM", "ROLE", "MEMBER NAME", "REGISTRATION NO."}
        header = set(reader.fieldnames or [])
        missing = required - header
        if missing:
            raise SystemExit(f"CSV is missing required columns: {', '.join(sorted(missing))}")
        for line_no, raw in enumerate(reader, start=2):
            team_name = (raw.get("TEAM") or "").strip()
            role = (raw.get("ROLE") or "").strip()
            name = (raw.get("MEMBER NAME") or "").strip()
            regno = _normalize_regno(raw.get("REGISTRATION NO.") or "")
            if not team_name and not name and not regno:
                continue
            if not team_name:
                raise SystemExit(f"line {line_no}: missing TEAM value")
            if not name:
                raise SystemExit(f"line {line_no}: missing MEMBER NAME for {team_name}")
            is_lead = role.lower() == "team leader"
            rows.append(MemberRow(team_name=team_name, role=role, name=name, registration_no=regno, is_lead=is_lead))
    if not rows:
        raise SystemExit("CSV contained no team rows")
    return rows


def _admin_session():
    """Privileged provisioning identity (same pattern as add_dev_account.py)."""
    from contextlib import contextmanager

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    @contextmanager
    def _ctx():
        url = settings.database_url_app.replace("app_api:app_api_dev", "admin_api:admin_api_dev")
        engine = create_engine(url, pool_pre_ping=True)
        try:
            with sessionmaker(bind=engine, expire_on_commit=False)() as s:
                yield s
        finally:
            engine.dispose()

    return _ctx()


def _pick_event(s, event_id: str | None) -> dict:
    if event_id:
        row = (
            s.execute(
                text(
                    "SELECT id, tenant_id, name, status, max_participants, max_teams FROM app.events WHERE id = CAST(:e AS uuid)"
                ),
                {"e": event_id},
            )
            .mappings()
            .first()
        )
    else:
        row = (
            s.execute(
                text(
                    "SELECT id, tenant_id, name, status, max_participants, max_teams FROM app.events ORDER BY created_at DESC LIMIT 1"
                )
            )
            .mappings()
            .first()
        )
    if row is None:
        raise SystemExit("no target event found (run the seed first, or pass --event-id)")
    return dict(row)


def main() -> None:
    if settings.environment != "development":
        sys.exit("refusing: this helper is dev-only (requires ENVIRONMENT=development)")

    ap = argparse.ArgumentParser(description="Import teams/participants from a CSV into the local bughunt DB.")
    ap.add_argument("--csv", required=True, help="Path to the attendance CSV")
    ap.add_argument("--event-id", help="Target event UUID (default: latest event)")
    ap.add_argument(
        "--password",
        default=None,
        help="Override password for all created accounts (default: each user's normalized registration number)",
    )
    ap.add_argument("--dry-run", action="store_true", help="Parse and report without writing")
    ap.add_argument(
        "--allow-nonlocal", action="store_true", help="Acknowledge a non-loopback DB target; requires --password"
    )
    args = ap.parse_args()

    from sqlalchemy.engine import make_url

    admin_url = settings.database_url_app.replace("app_api:app_api_dev", "admin_api:admin_api_dev")
    nonlocal_hosts = sorted(
        {
            url.host or ""
            for url in (make_url(settings.database_url_app), make_url(admin_url))
            if (url.host or "") not in ("127.0.0.1", "localhost", "::1", "")
        }
    )
    if nonlocal_hosts and not args.allow_nonlocal:
        sys.exit(
            "refusing: DB target(s) are not loopback "
            f"({', '.join(nonlocal_hosts)}); this helper is for the local dev cluster. "
            "Pass --allow-nonlocal together with an explicit --password to override."
        )
    if args.allow_nonlocal and args.password is None:
        sys.exit(
            "refusing: --allow-nonlocal requires an explicit --password (per-user registration-number passwords are refused off-box)"
        )

    csv_path = Path(args.csv).expanduser().resolve()
    if not csv_path.exists():
        sys.exit(f"CSV not found: {csv_path}")

    members = parse_csv(csv_path)
    # Group by team name while preserving CSV order.
    team_order: list[str] = []
    teams: dict[str, list[MemberRow]] = {}
    for m in members:
        if m.team_name not in teams:
            team_order.append(m.team_name)
            teams[m.team_name] = []
        teams[m.team_name].append(m)

    # Validate: one leader per team.
    for tname in team_order:
        leaders = [m for m in teams[tname] if m.is_lead]
        if len(leaders) != 1:
            raise SystemExit(f"{tname}: expected exactly 1 Team Leader row, found {len(leaders)}")

    # Precompute emails (deterministic). Detect collisions inside the CSV.
    seen_emails: dict[str, str] = {}
    planned: list[tuple[MemberRow, str]] = []
    for idx, m in enumerate(members, start=1):
        email = _email_for(m.registration_no, m.name, idx)
        owner = seen_emails.get(email)
        if owner is not None:
            raise SystemExit(
                f"duplicate generated email {email!r} for {owner!r} and {m.name!r}; fix the CSV or registration numbers"
            )
        seen_emails[email] = m.name
        planned.append((m, email))

    # Members grouped by team (CSV order preserved within each team).
    planned_teams: dict[str, list[tuple[MemberRow, str]]] = {tname: [] for tname in team_order}
    for m, email in planned:
        planned_teams[m.team_name].append((m, email))

    print(f"CSV: {csv_path}")
    print(f"Teams: {len(team_order)}  Participants: {len(planned)}")
    for tname in team_order:
        print(f"  - {tname}: {format_team_roster(planned_teams[tname])}")

    if args.dry_run:
        print("dry-run: no changes written")
        return

    from app import security
    from app.flow import init_participant_flow

    def _password_for(member: MemberRow) -> str:
        if args.password is not None:
            return args.password
        if not member.registration_no:
            raise SystemExit(
                f"{member.team_name} / {member.name}: missing registration number, cannot derive password "
                "(pass --password to override)"
            )
        return member.registration_no

    created_teams = 0
    reused_teams = 0
    created_users = 0
    reused_users = 0
    added_memberships = 0
    skipped_memberships = 0

    with _admin_session() as s:
        event = _pick_event(s, args.event_id)
        event_id = str(event["id"])
        tenant_id = str(event["tenant_id"])
        print(f"Target event: {event['name']} ({event_id}, status={event['status']})")

        # Capacity check up front (best-effort; per-row checks also apply).
        existing_team_count = int(
            s.execute(
                text("SELECT count(*) FROM app.teams WHERE event_id = CAST(:e AS uuid)"),
                {"e": event_id},
            ).scalar_one()
        )
        new_team_names = [
            t
            for t in team_order
            if s.execute(
                text("SELECT 1 FROM app.teams WHERE event_id = CAST(:e AS uuid) AND lower(name) = lower(:n)"),
                {"e": event_id, "n": t},
            ).first()
            is None
        ]
        if existing_team_count + len(new_team_names) > int(event["max_teams"]):
            raise SystemExit(
                f"team cap would be exceeded: existing={existing_team_count} new={len(new_team_names)} max_teams={event['max_teams']}"
            )

        existing_member_count = int(
            s.execute(
                text(
                    "SELECT count(DISTINCT tm.user_id) FROM app.team_members tm "
                    "JOIN app.teams t ON t.id = tm.team_id WHERE t.event_id = CAST(:e AS uuid)"
                ),
                {"e": event_id},
            ).scalar_one()
        )
        # Count how many emails are not already a member of this event.
        incoming_new = 0
        for _m, email in planned:
            existing_user = s.execute(
                text(
                    "SELECT id FROM app.users WHERE lower(email) = lower(:e) AND tenant_id = CAST(:t AS uuid) LIMIT 1"
                ),
                {"e": email, "t": tenant_id},
            ).first()
            if existing_user is None:
                incoming_new += 1
            else:
                in_event = s.execute(
                    text(
                        "SELECT 1 FROM app.team_members tm JOIN app.teams t ON t.id = tm.team_id "
                        "WHERE tm.user_id = :u AND t.event_id = CAST(:e AS uuid)"
                    ),
                    {"u": existing_user[0], "e": event_id},
                ).first()
                if in_event is None:
                    incoming_new += 1
        if existing_member_count + incoming_new > int(event["max_participants"]):
            raise SystemExit(
                f"participant cap would be exceeded: existing={existing_member_count} incoming_new={incoming_new} "
                f"max_participants={event['max_participants']}"
            )

        team_ids: dict[str, str] = {}
        for tname in team_order:
            row = s.execute(
                text("SELECT id FROM app.teams WHERE event_id = CAST(:e AS uuid) AND lower(name) = lower(:n) LIMIT 1"),
                {"e": event_id, "n": tname},
            ).first()
            if row is not None:
                team_ids[tname] = str(row[0])
                reused_teams += 1
                print(f"team exists: {tname} ({team_ids[tname]})")
            else:
                team_id = str(uuid7())
                join_code = secrets.token_hex(4).upper()
                s.execute(
                    text(
                        "INSERT INTO app.teams (id, event_id, name, join_code) "
                        "VALUES (CAST(:i AS uuid), CAST(:e AS uuid), :n, :jc)"
                    ),
                    {"i": team_id, "e": event_id, "n": tname, "jc": join_code},
                )
                team_ids[tname] = team_id
                created_teams += 1
                print(f"team created: {tname} ({team_id}, join_code={join_code})")

        # Process members grouped by team (team order, CSV order within team);
        # `m` is the CURRENT member. Print the team name once per team and
        # include it on every member line. (`m` must not leak in from earlier
        # loops - the member data comes from this iteration.)
        grouped_planned = [pair for tname in team_order for pair in planned_teams[tname]]
        current_team: str | None = None
        for m, email in grouped_planned:
            if m.team_name != current_team:
                current_team = m.team_name
                print(f"team: {current_team}")
            team_id = team_ids[m.team_name]
            user_row = (
                s.execute(
                    text(
                        "SELECT id, role FROM app.users WHERE lower(email) = lower(:e) AND tenant_id = CAST(:t AS uuid) LIMIT 1"
                    ),
                    {"e": email, "t": tenant_id},
                )
                .mappings()
                .first()
            )

            if user_row is None:
                user_id = str(uuid7())
                password_hash = security.hash_password(_password_for(m))
                s.execute(
                    text(
                        "INSERT INTO app.users (id, tenant_id, email, name, role, password_hash, registration_id) "
                        "VALUES (CAST(:i AS uuid), CAST(:t AS uuid), :e, :n, 'participant', :p, :reg)"
                    ),
                    {
                        "i": user_id,
                        "t": tenant_id,
                        "e": email.lower(),
                        "n": m.name,
                        "p": password_hash,
                        "reg": m.registration_no or None,
                    },
                )
                created_users += 1
                print(f"  user created: {m.name} <{email.lower()}> reg={m.registration_no or '-'} team={m.team_name}")
            else:
                user_id = str(user_row["id"])
                if user_row["role"] != "participant":
                    raise SystemExit(
                        f"user {email} exists but role is {user_row['role']}; refusing to attach as participant"
                    )
                password_hash = security.hash_password(_password_for(m))
                s.execute(
                    text(
                        "UPDATE app.users SET name = :n, registration_id = COALESCE(registration_id, :reg), "
                        "password_hash = :p "
                        "WHERE id = CAST(:i AS uuid)"
                    ),
                    {"n": m.name, "reg": m.registration_no or None, "p": password_hash, "i": user_id},
                )
                reused_users += 1
                print(f"  user exists:  {m.name} <{email.lower()}> ({user_id}) team={m.team_name}")

            # Membership in this event/team.
            existing_membership = (
                s.execute(
                    text(
                        "SELECT tm.id, tm.team_id, t.name AS team_name FROM app.team_members tm "
                        "JOIN app.teams t ON t.id = tm.team_id "
                        "WHERE tm.user_id = CAST(:u AS uuid) AND t.event_id = CAST(:e AS uuid) LIMIT 1"
                    ),
                    {"u": user_id, "e": event_id},
                )
                .mappings()
                .first()
            )
            if existing_membership is None:
                s.execute(
                    text(
                        "INSERT INTO app.team_members (id, team_id, user_id, is_lead) "
                        "VALUES (CAST(:i AS uuid), CAST(:t AS uuid), CAST(:u AS uuid), :lead)"
                    ),
                    {"i": str(uuid7()), "t": team_id, "u": user_id, "lead": bool(m.is_lead)},
                )
                added_memberships += 1
            elif str(existing_membership["team_id"]) == team_id:
                # Ensure lead flag is correct for the existing row.
                s.execute(
                    text(
                        "UPDATE app.team_members SET is_lead = :lead "
                        "WHERE team_id = CAST(:t AS uuid) AND user_id = CAST(:u AS uuid)"
                    ),
                    {"lead": bool(m.is_lead), "t": team_id, "u": user_id},
                )
                skipped_memberships += 1
            else:
                raise SystemExit(
                    f"user {email} is already in team {existing_membership['team_name']} for this event; "
                    f"refusing to also add to {m.team_name}"
                )

            # Initialize flow state (idempotent) so the participant can enter the event.
            init_participant_flow(s, event_id, user_id)

        s.commit()

    print("")
    print("Import complete")
    print(f"  teams:       created={created_teams} reused={reused_teams}")
    print(f"  users:       created={created_users} reused={reused_users}")
    print(f"  memberships: added={added_memberships} already_present={skipped_memberships}")
    if args.password is not None:
        print("  password:    (the explicit --password override you provided)")
    else:
        print("  password:    each user's normalized registration number (CSV REGISTRATION NO.)")
    print(f"  login email format: <registration-no>@{EMAIL_DOMAIN} (lowercased, non-alphanum -> '-')")


if __name__ == "__main__":
    main()
