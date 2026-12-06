#!/usr/bin/env python3
"""One-time staff-driven bulk registration import from a Google Form .xlsx export.

Club event "Fall Back" (Bug Hunt CTF). Reads the Google Forms "Responses"
export (one row per team; member names + registration numbers across a
Solo/Duo/Trio/Quadra grid; typically only the team leader has an email),
and creates event teams + passwordless participant accounts.

Modes
-----
convert   Pure, no database and no API: parse the spreadsheet and emit a JSON
          report of teams, members and anomalies (the "converter").
preview   Call the staff API dry-run endpoint against a live event; no writes.
commit    Call the staff API commit endpoint; atomically creates teams,
          participant accounts and memberships. Safe/idempotent re-run.

preview/commit target a DEPLOYED stack over HTTPS against the staff (admin)
origin; no direct database access is required. Auth is the normal staff
login + step-up (a re-entered password); no secrets are stored.

Credentials are read from arguments or environment, NEVER from source:
  --password / BUGHUNT_STAFF_PASSWORD        staff password (required for preview/commit)
  --email / BUGHUNT_STAFF_EMAIL              staff account email (organizer/admin)
  --base-url / BUGHUNT_STAFF_BASE_URL        staff API origin, e.g. https://admin.example.org
  --tenant / BUGHUNT_TENANT_SLUG             optional tenant slug for login

Examples
--------
  # Converter only (no stack):
  backend/.venv/bin/python scripts/import_registrations.py convert \
      "Fall-Back registration form (Responses).xlsx"

  # Preview against a deployed staff API:
  BUGHUNT_STAFF_PASSWORD=... backend/.venv/bin/python scripts/import_registrations.py preview \
      --base-url https://admin.example.org --event-id <uuid> \
      --email organizer@example.org "Fall-Back registration form (Responses).xlsx"

  # Apply (one transaction; safe to re-run; re-checks file sha256):
  BUGHUNT_STAFF_PASSWORD=... backend/.venv/bin/python scripts/import_registrations.py commit \
      --base-url https://admin.example.org --event-id <uuid> \
      --email organizer@example.org "Fall-Back registration form (Responses).xlsx"

Exit codes: 0 ok; 2 usage; 3 anomalies present in convert mode (still prints);
4 API/auth error; 5 import blocked (preview has errors).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND = REPO_ROOT / "backend"
sys.path.insert(0, str(BACKEND))

# Exit codes (documented in the module docstring).
EXIT_OK = 0
EXIT_USAGE = 2
EXIT_ANOMALIES = 3
EXIT_API = 4
EXIT_BLOCKED = 5


def _die(message: str, code: int) -> None:
    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(code)


def _read_file(path: str) -> bytes:
    p = Path(path)
    if not p.is_file():
        _die(f"file not found: {p}", EXIT_USAGE)
    return p.read_bytes()


def cmd_convert(args: argparse.Namespace) -> int:
    from app.registration_import import convert_registration_xlsx

    data = _read_file(args.file)
    report = convert_registration_xlsx(data, filename=Path(args.file).name, team_name_template=args.team_name_template)
    text_out = json.dumps(report, indent=2, sort_keys=False)
    if args.out:
        Path(args.out).write_text(text_out + "\n", encoding="utf-8")
        print(f"wrote {args.out}")
    else:
        print(text_out)
    if args.anomalies_only:
        return EXIT_ANOMALIES if report["anomalies"] else EXIT_OK
    return EXIT_OK


# --- minimal stdlib HTTP + multipart (no third-party deps) -----------------


def _http(
    method: str,
    url: str,
    *,
    token: str | None = None,
    json_body: dict | None = None,
    multipart: tuple[str, bytes, str, list[tuple[str, str]]] | None = None,
) -> dict:
    headers: dict[str, str] = {"Accept": "application/json", "X-BHCTF-Client": "cli"}
    body: bytes | None = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if json_body is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(json_body).encode("utf-8")
    if multipart is not None:
        field_name, content, filename, extra_fields = multipart
        boundary = f"----bhctf{uuid.uuid4().hex}"
        parts: list[bytes] = []
        for k, v in extra_fields:
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'
            f"Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet\r\n\r\n".encode()
        )
        parts.append(content)
        parts.append(f"\r\n--{boundary}--\r\n".encode())
        body = b"".join(parts)
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        _die(f"API {method} {url} -> HTTP {exc.code}: {detail[:2000]}", EXIT_API)
    except urllib.error.URLError as exc:
        _die(f"cannot reach {url}: {exc.reason}", EXIT_API)
    except json.JSONDecodeError as exc:
        _die(f"API {method} {url} returned invalid JSON: {exc}", EXIT_API)


def _login_and_step_up(base: str, email: str, password: str, tenant: str | None) -> str:
    payload: dict = {"email": email, "password": password}
    if tenant:
        payload["tenant"] = tenant
    res = _http("POST", f"{base}/v1/auth/login", json_body=payload)
    token = res.get("access_token")
    if not token:
        _die("login did not return an access token", EXIT_API)
    _http("POST", f"{base}/v1/auth/step-up", token=token, json_body={"password": password})
    return token


def _multipart_fields(args: argparse.Namespace, extra: list[tuple[str, str]]) -> list[tuple[str, str]]:
    fields = list(extra)
    fields.append(("create_teams", "true" if args.create_teams else "false"))
    fields.append(("team_name_template", args.team_name_template))
    fields.append(("require_all_members_have_email", "true" if args.require_all_members_have_email else "false"))
    return fields


def cmd_preview(args: argparse.Namespace) -> int:
    base = args.base_url.rstrip("/")
    data = _read_file(args.file)
    token = _login_and_step_up(base, args.email, args.password, args.tenant)
    url = f"{base}/v1/admin/events/{args.event_id}/registration-import/preview"
    res = _http("POST", url, token=token, multipart=("file", data, Path(args.file).name, _multipart_fields(args, [])))
    print(json.dumps(res, indent=2))
    if not res.get("can_commit"):
        return EXIT_BLOCKED
    return EXIT_OK


def cmd_commit(args: argparse.Namespace) -> int:
    base = args.base_url.rstrip("/")
    data = _read_file(args.file)
    token = _login_and_step_up(base, args.email, args.password, args.tenant)
    url = f"{base}/v1/admin/events/{args.event_id}/registration-import/commit"
    extra: list[tuple[str, str]] = []
    if args.expected_sha256:
        extra.append(("expected_sha256", args.expected_sha256))
    res = _http(
        "POST", url, token=token, multipart=("file", data, Path(args.file).name, _multipart_fields(args, extra))
    )
    print(json.dumps(res, indent=2))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Bulk registration import from a Google Form .xlsx Responses export.")
    sub = ap.add_subparsers(dest="mode", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("file", help="Path to the Google Forms 'Responses' .xlsx export.")
    common.add_argument(
        "--create-teams",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Create missing teams (default true).",
    )
    common.add_argument(
        "--team-name-template",
        default="Team {n:02d} - {leader}",
        help="Team name template; placeholders {n}, {leader}, {reg_no}.",
    )
    common.add_argument(
        "--require-all-members-have-email",
        action="store_true",
        default=False,
        help="Fail instead of assigning synthetic emails to members without email.",
    )

    p_convert = sub.add_parser("convert", parents=[common], help="Parse only; emit JSON (no database, no API).")
    p_convert.add_argument("--out", help="Write JSON report to this path instead of stdout.")
    p_convert.add_argument("--anomalies-only", action="store_true", help="Exit 3 if any anomaly is found.")
    p_convert.set_defaults(func=cmd_convert)

    for name, fn in (("preview", cmd_preview), ("commit", cmd_commit)):
        p = sub.add_parser(name, parents=[common], help=f"{name} against a live staff API event.")
        p.add_argument(
            "--base-url",
            default=os.environ.get("BUGHUNT_STAFF_BASE_URL"),
            help="Staff API origin (or BUGHUNT_STAFF_BASE_URL).",
        )
        p.add_argument("--event-id", required=True, help="Target event UUID.")
        p.add_argument(
            "--email",
            default=os.environ.get("BUGHUNT_STAFF_EMAIL"),
            help="Staff organizer/admin email (or BUGHUNT_STAFF_EMAIL).",
        )
        p.add_argument(
            "--password",
            default=os.environ.get("BUGHUNT_STAFF_PASSWORD"),
            help="Staff password (or BUGHUNT_STAFF_PASSWORD); never stored.",
        )
        p.add_argument(
            "--tenant",
            default=os.environ.get("BUGHUNT_TENANT_SLUG"),
            help="Optional tenant slug for login (or BUGHUNT_TENANT_SLUG).",
        )
        if name == "commit":
            p.add_argument("--expected-sha256", help="Require the file's sha256 to match a prior preview.")
        p.set_defaults(func=fn)

    args = ap.parse_args()
    if args.mode in ("preview", "commit"):
        if not args.base_url:
            ap.error("--base-url (or BUGHUNT_STAFF_BASE_URL) is required")
        if not args.email:
            ap.error("--email (or BUGHUNT_STAFF_EMAIL) is required")
        if not args.password:
            ap.error("--password (or BUGHUNT_STAFF_PASSWORD) is required")
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
