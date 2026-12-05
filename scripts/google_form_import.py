#!/usr/bin/env python3
"""Convert a "Fall Back" Google Form (Responses) .xlsx export into the
normalized participant-import CSV consumed by
``POST /v1/admin/events/{event_id}/participants/import/commit``.

The Google Form is a team-registration form: one row per TEAM, with the team
leader's name/reg/email in the first columns and the other members spread across
a grid of "Member N Name / Reg.No." columns that changes shape with the team
size (Solo / Duo / Quadra). This script flattens that grid into one CSV row per
PARTICIPANT:

    email,name,team_name,team_size

Only the team leader has an email in the form. Members without an email are
emitted with an empty ``email`` cell and reported as anomalies; the importer
(ADM-GAP-03) rejects blank emails, so the organizer either collects member
emails at check-in (walk-in registration) or re-runs with ``--synthesize-email``
to derive ``<reg>@vitbhopal.ac.in`` placeholders (clearly flagged, verify before
use).

No third-party dependency: .xlsx is read with the standard library only
(zipfile + xml), so the operator needs nothing installed.

Usage (from the repo root):
    python scripts/google_form_import.py ~/Downloads/Fall-Back*.xlsx --out /tmp/import.csv
    python scripts/google_form_import.py form.xlsx --synthesize-email --out import.csv

Exit code is non-zero when anomalies are found AND ``--strict`` is given.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import zipfile
from xml.etree import ElementTree as ET

_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
# Candidate (name, reg) grid columns, by header substring. The form's grid
# headers all contain "Member" and "Name"/"Reg.No."; we collect every pair.
_NAME_HINTS = ("member", "name")
_REG_HINTS = ("reg.no", "reg no", "reg.no.", "regno")
_LEADER_NAME = "name"
_LEADER_REG = "reg.no."
_LEADER_EMAIL = "email"
_TEAM_SIZE = "team size"


def _col_to_index(ref: str) -> tuple[int, int]:
    m = re.match(r"([A-Z]+)(\d+)", ref)
    assert m, ref
    col = 0
    for ch in m.group(1):
        col = col * 26 + (ord(ch) - 64)
    return col - 1, int(m.group(2))


def read_xlsx_rows(path: str) -> list[list[str]]:
    """Return the first worksheet as a list of rows (list of cell strings)."""
    with zipfile.ZipFile(path) as z:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall(f"{_NS}si"):
                shared.append("".join(t.text or "" for t in si.iter(f"{_NS}t")))
        sheet = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))

    grid: dict[int, dict[int, str]] = {}
    max_col = 0
    for c in sheet.iter(f"{_NS}c"):
        ref = c.get("r")
        if not ref:
            continue
        col, row = _col_to_index(ref)
        max_col = max(max_col, col)
        v = c.find(f"{_NS}v")
        val = ""
        if v is not None and v.text is not None:
            val = shared[int(v.text)] if c.get("t") == "s" else v.text
        grid.setdefault(row, {})[col] = val

    rows: list[list[str]] = []
    for r in sorted(grid):
        cells = grid[r]
        rows.append([(cells.get(i, "") or "").strip() for i in range(max_col + 1)])
    return rows


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip()).lower()


def _split_team_size(raw: str) -> int:
    m = re.search(r"(\d+)", raw or "")
    if m:
        return int(m.group(1))
    low = (raw or "").lower()
    if "solo" in low:
        return 1
    if "duo" in low:
        return 2
    if "quad" in low:
        return 4
    return 0


def normalize_rows(rows: list[list[str]], *, synthesize_email: bool = False) -> tuple[list[dict], list[str]]:
    """Flatten form rows into normalized participant dicts + anomaly messages.

    Returns (participants, anomalies). Each participant is
    ``{email, name, team_name, team_size}``.
    """
    if not rows:
        return [], ["empty sheet"]
    header = [_norm(h) for h in rows[0]]

    def find(*needles: str) -> int | None:
        for i, h in enumerate(header):
            if all(n in h for n in needles):
                return i
        return None

    def cell(row: list[str], idx: int | None) -> str:
        if idx is None or idx >= len(row):
            return ""
        return (row[idx] or "").strip()

    leader_name_i = find(_LEADER_NAME)
    leader_reg_i = find(*_REG_HINTS) if _LEADER_REG not in header else header.index(_LEADER_REG)
    leader_email_i = header.index(_LEADER_EMAIL) if _LEADER_EMAIL in header else None
    team_size_i = header.index(_TEAM_SIZE) if _TEAM_SIZE in header else find("team")

    # (name, reg) grid column pairs: a "Name" column immediately followed by a
    # "Reg" column, excluding the leader columns.
    name_cols = [i for i, h in enumerate(header) if "name" in h and i != leader_name_i]
    reg_cols = [i for i, h in enumerate(header) if "reg" in h and i != leader_reg_i]

    participants: list[dict] = []
    anomalies: list[str] = []

    for ridx, row in enumerate(rows[1:], start=2):  # data rows (1-based, header=1)
        if not any((c or "").strip() for c in row):
            continue
        leader_name = cell(row, leader_name_i)
        leader_reg = cell(row, leader_reg_i)
        leader_email = cell(row, leader_email_i).lower()
        team_size = _split_team_size(cell(row, team_size_i))

        if not leader_name and not leader_reg:
            anomalies.append(f"row {ridx}: no leader name/reg; skipped")
            continue

        team_name = f"{leader_name} ({leader_reg})"[:120] if leader_name else leader_reg[:120]

        # Collect (name, reg) pairs from the grid.
        members: list[tuple[str, str]] = []
        if leader_name or leader_reg:
            members.append((leader_name, leader_reg))
        for nc in name_cols:
            # find the nearest reg column to the right of this name column
            reg_c = next((rc for rc in reg_cols if rc > nc and rc - nc <= 2), None)
            nm = cell(row, nc)
            rg = cell(row, reg_c) if reg_c is not None else ""
            if nm or rg:
                members.append((nm, rg))

        # Dedupe by normalized reg (fallback to name).
        seen: set[str] = set()
        uniq: list[tuple[str, str]] = []
        for nm, rg in members:
            key = _norm(rg) or _norm(nm)
            if not key or key in seen:
                continue
            seen.add(key)
            uniq.append((nm, rg))

        if team_size and len(uniq) not in (team_size, team_size + 1):
            # +1 tolerance: the leader is sometimes duplicated across grids.
            anomalies.append(
                f"row {ridx}: team '{team_name}' size {team_size} but {len(uniq)} members found"
            )

        for mi, (nm, rg) in enumerate(uniq):
            email = leader_email if mi == 0 else ""
            if not email and synthesize_email and rg:
                email = f"{rg.lower()}@vitbhopal.ac.in"
            if not email:
                anomalies.append(f"row {ridx}: member '{nm or rg}' has no email")
            participants.append(
                {
                    "email": email,
                    "name": nm or rg,
                    "team_name": team_name,
                    "team_size": str(team_size) if team_size else "",
                }
            )

    return participants, anomalies


def write_csv(participants: list[dict], out_path: str) -> None:
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["email", "name", "team_name", "team_size"])
        writer.writeheader()
        for p in participants:
            writer.writerow(p)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Convert a Fall Back Google Form .xlsx to import CSV.")
    ap.add_argument("xlsx", help="path to the Google Form (Responses).xlsx export")
    ap.add_argument("--out", default="-", help="output CSV path (default: stdout)")
    ap.add_argument(
        "--synthesize-email",
        action="store_true",
        help="derive <reg>@vitbhopal.ac.in for members with no email (verify before use)",
    )
    ap.add_argument("--strict", action="store_true", help="exit non-zero when anomalies are found")
    args = ap.parse_args(argv)

    rows = read_xlsx_rows(args.xlsx)
    participants, anomalies = normalize_rows(rows, synthesize_email=args.synthesize_email)

    if args.out == "-":
        writer = csv.DictWriter(sys.stdout, fieldnames=["email", "name", "team_name", "team_size"])
        writer.writeheader()
        for p in participants:
            writer.writerow(p)
    else:
        write_csv(participants, args.out)

    print(f"\n{len(participants)} participant rows written to {args.out}", file=sys.stderr)
    if anomalies:
        print(f"{len(anomalies)} anomalies (review before import):", file=sys.stderr)
        for a in anomalies:
            print(f"  - {a}", file=sys.stderr)
    if anomalies and args.strict:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())