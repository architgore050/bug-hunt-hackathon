"""Bulk registration import domain module for Google Forms .xlsx exports.

Parses the club's Google Form "Responses" .xlsx export (one row per team,
with member names and registration numbers spread across Solo / Duo / Trio /
Quadra grid sections whose shape depends on the declared team size; typically
only the team leader has an email address) using only the Python standard
library (``zipfile`` + ``xml.etree.ElementTree``), validates the parsed rows
against the platform's event, team and participant constraints, and commits
the idempotent import transaction.

ACTUAL FORM LAYOUT (1-based columns of sheet 1, verified against the real
"Fall Back registration form (Responses).xlsx" export):

- A  Timestamp
- B  Name                         (team leader's name)
- C  Reg.No.                      (team leader's registration number)
- D  Email                        (team leader's email; usually empty)
- E  Team size                    ("Solo (1)", "Duo (2)", "Trio (3)", "Quadra (4)", with price)
- F/G    Solo section member name + reg no.
- H/I/J/K          Duo section member 1 + member 2 (name, reg no.)
- L/M/N/O/P/Q      Trio section member 1 + member 2 + member 3
- R/S/T/U/V/W/X/Y  Quadra section member 1 + member 2 + member 3 + member 4
- Z  Attach the payment screenshot
- AA 12-Digit transaction ID
- AB-AE Referral (if applicable)
- AF Email Address                (team leader's email; the usual location)

Only the section matching the chosen team size is filled in a given row; the
top-level leader (B/C) is ALWAYS asked and is merged in as the first member.
The parser collects every populated (name, reg no.) pair in form order and
de-duplicates by registration number (then by name), so a member listed both
at top level and inside a section counts once.

PARTICIPANT ACCOUNTS: every member of every parsed team becomes a
passwordless ``participant`` account. A member with a known, valid email uses
it; otherwise (typically everyone but the team leader) a deterministic VIT
Bhopal college address is assigned as ``<name>.<registration number>`` at
``@vitbhopal.ac.in`` (lowercased, whitespace collapsed, characters invalid in
an email local part replaced by dots), the account can be given a password by
an organizer through the admin password-reset route, and a ``MISSING_EMAIL`` /
``SYNTHETIC_EMAIL`` anomaly is surfaced. The domain is configurable through
``RegistrationImportOptions.synthetic_email_domain``.

IDEMPOTENT RE-RUN: teams are matched by rendered name within the event;
participants are matched by tenant + lower(email); memberships use
``ON CONFLICT (team_id, user_id) DO NOTHING``. A re-run of the same file
against the same event creates nothing new and reports
``already_in_team`` / ``existing_user`` instead of duplicating. The whole
commit runs in ONE transaction while holding the event row ``FOR UPDATE``.

Never imports ``gt`` or any ground-truth symbol; operates exclusively on the
``app`` schema within the caller's ``Session`` transaction.
"""

from __future__ import annotations

import hashlib
import io
import re
import secrets
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.utils import parseaddr
from typing import Any
from xml.etree import ElementTree as ET

from sqlalchemy import text
from sqlalchemy.orm import Session

from .audit import audit_write
from .config import settings
from .db import uuid7
from .errors import ApiError
from .flow import init_participant_flow
from .tenancy import require_event_in_tenant

MAX_XLSX_BYTES = 4 * 1024 * 1024
# The compressed upload is bounded by MAX_XLSX_BYTES, but XML expands: cap each
# member we read so a crafted archive cannot exhaust the staff API's memory.
MAX_XLSX_UNCOMPRESSED_BYTES = 32 * 1024 * 1024
DEFAULT_TEAM_NAME_TEMPLATE = "Team {n:02d} - {leader}"
# VIT Bhopal college address domain for members whose email the registration
# form did not collect. The local part is derived from name + registration
# number so the address is deterministic and identifies the member.
SYNTHETIC_EMAIL_DOMAIN = "vitbhopal.ac.in"
MAX_EMAIL_LOCAL_PART = 64

# Event statuses in which a registration import is refused.
CLOSED_EVENT_STATUSES = ("closed", "finalized", "archived")

_XLSX_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_XML_NS = {"s": _XLSX_NS}

# Simple, strict single-address email check (no display names, no multiple addresses).
_EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,}$")

# 1-based (name_column, reg_number_column) member slots in Google Form order.
# Top-level leader is always slot ("top-level", 2, 3); every populated pair
# below is collected and then de-duplicated. See module docstring for the
# verified real-world layout. Column indices map to:
#   Solo    F/G              Duo    H/I J/K
#   Trio    L/M N/O P/Q      Quadra R/S T/U V/W X/Y
MEMBER_SLOT_COLUMNS: tuple[tuple[int, int], ...] = (
    (6, 7),  # Solo: Member name + Reg.No. 2
    (8, 9),  # Duo member 1 (team leader)
    (10, 11),  # Duo member 2
    (12, 13),  # Trio member 1 (team leader)
    (14, 15),  # Trio member 2
    (16, 17),  # Trio member 3
    (18, 19),  # Quadra member 1 (team leader)
    (20, 21),  # Quadra member 2
    (22, 23),  # Quadra member 3
    (24, 25),  # Quadra member 4
)
LEADER_NAME_COLUMN = 2
LEADER_REG_COLUMN = 3
LEADER_EMAIL_COLUMN = 4  # D "Email"
LEADER_EMAIL_ALT_COLUMN = 32  # AF "Email Address"
TEAM_SIZE_COLUMN = 5  # E
PAYMENT_SCREENSHOT_COLUMN = 26  # Z
TRANSACTION_ID_COLUMN = 27  # AA
TEMPLATE_KEYS = frozenset({"n", "leader", "reg_no"})


def is_valid_email(email: str) -> bool:
    """Return True when ``email`` is a syntactically valid single email address."""
    if not email or len(email) > 320:
        return False
    parsed_name, parsed_addr = parseaddr(email.strip())
    if parsed_name or parsed_addr != email.strip():
        return False
    return bool(_EMAIL_RE.match(email.strip()))


def normalize_reg_no(raw: str | float | int | None) -> str:
    """Normalize a registration number cell value (strip spaces, uppercase, no trailing .0)."""
    if raw is None:
        return ""
    if isinstance(raw, float):
        if raw.is_integer():
            return str(int(raw))
        return f"{raw:.10f}".rstrip("0").rstrip(".")
    if isinstance(raw, int):
        return str(raw)
    s = re.sub(r"\s+", "", str(raw).strip())
    # Numeric junk from spreadsheet exports ("272.0", "25BAI10918.0" never,
    # but integer-valued floats like "272.0") loses its trailing ".0".
    if re.fullmatch(r"[+-]?\d+\.0+", s):
        s = s.split(".", 1)[0]
    return s.upper()


def normalize_name(raw: str | None) -> str:
    """Collapse internal whitespace runs and strip leading/trailing whitespace."""
    if raw is None:
        return ""
    return " ".join(str(raw).split())


def _email_token(value: str) -> str:
    """Normalize one identity component for use inside an email local part.

    Lowercase, trim, collapse whitespace, and replace every character that is
    not valid in an email local part with a single dot, so "Ayush  Gautam"
    becomes ``ayush.gautam``.
    """
    text = re.sub(r"\s+", " ", value or "").strip().lower()
    text = re.sub(r"[^a-z0-9._-]+", ".", text)
    return re.sub(r"\.{2,}", ".", text).strip(".-_")


def synthetic_email_for(
    member_registration_id: str,
    member_name: str,
    member_index: int,
    domain: str = SYNTHETIC_EMAIL_DOMAIN,
) -> str:
    """Deterministic VIT Bhopal address for a member whose email is unknown.

    The local part is ``<name>.<registration number>``. When one component is
    missing the other carries the identity, with ``member_index`` as the
    last-resort discriminator (the caller passes a file-wide index), so the
    address stays deterministic and collision-safe within one sheet.
    """
    name_key = _email_token(member_name)
    reg_key = _email_token(member_registration_id)
    if reg_key:
        # The registration number is the unique part: keep it whole and cap
        # only the name prefix so truncation cannot merge two members.
        reg_part = reg_key[:MAX_EMAIL_LOCAL_PART]
        budget = MAX_EMAIL_LOCAL_PART - len(reg_part) - 1
        head = name_key[:budget].rstrip(".-_") if budget > 0 else ""
        local = f"{head}.{reg_part}" if head else reg_part
    elif name_key:
        suffix = f".{member_index}"
        budget = MAX_EMAIL_LOCAL_PART - len(suffix)
        head = name_key[:budget].rstrip(".-_") or "member"
        local = f"{head}{suffix}"
    else:
        local = f"member-{member_index}"
    return f"{local}@{domain}"


def _col_letters_to_index(col_letters: str) -> int:
    """Convert Excel column letters (e.g. 'A', 'AF') to a 1-based integer index."""
    idx = 0
    for ch in col_letters.upper():
        if "A" <= ch <= "Z":
            idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx


def _excel_serial_to_iso(serial_text: str) -> str:
    """Convert an Excel 1900-system serial date string to an ISO-8601 UTC string."""
    try:
        serial = float(serial_text)
        if 20000 < serial < 100000:
            dt = datetime(1899, 12, 30, tzinfo=UTC) + timedelta(days=serial)
            return dt.isoformat()
    except (ValueError, OverflowError):
        pass
    return serial_text.strip()


def _format_raw_cell(raw: str, col_idx: int) -> str:
    """Format a raw XML cell string into a clean string value."""
    val = raw.strip()
    if not val:
        return ""
    if col_idx == 1:
        return _excel_serial_to_iso(val)
    # Check if numeric float or scientific notation from Google Sheets export
    try:
        num = float(val)
        if num.is_integer() and abs(num) < 1e15:
            return str(int(num))
    except ValueError:
        pass
    return val


@dataclass
class ParsedMember:
    """One team member extracted from a Google Form response row."""

    name: str
    registration_id: str
    email: str = ""
    source_column: str = ""
    is_lead: bool = False


@dataclass
class ParsedTeamRow:
    """One non-empty team row parsed from the Google Form Responses sheet."""

    row_number: int
    timestamp: str
    declared_team_size: int | None
    declared_team_size_raw: str
    payment_screenshot_url: str
    transaction_id: str
    leader_email: str = ""
    members: list[ParsedMember] = field(default_factory=list)


@dataclass
class RegistrationImportOptions:
    """Options controlling how parsed registration rows map to teams and users."""

    create_teams: bool = True
    team_name_template: str = DEFAULT_TEAM_NAME_TEMPLATE
    require_all_members_have_email: bool = False
    synthetic_email_domain: str = SYNTHETIC_EMAIL_DOMAIN


@dataclass
class MemberPreview:
    """Preview entry for a single member in a team row."""

    row_number: int
    name: str
    registration_id: str
    email: str
    is_lead: bool
    has_email: bool
    email_is_synthetic: bool
    # "to_create" | "existing_user" | "already_in_team" | "error"
    status: str
    existing_user_id: str | None = None
    existing_team_id: str | None = None
    notes: list[str] = field(default_factory=list)


@dataclass
class TeamPreview:
    """Preview entry for a single team row."""

    row_number: int
    proposed_name: str
    existing_team_id: str | None
    team_status: str  # "to_create" | "existing" | "error"
    declared_team_size: int | None
    declared_team_size_raw: str
    timestamp: str
    payment_screenshot_url: str
    transaction_id: str
    members: list[MemberPreview] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    anomalies: list[str] = field(default_factory=list)


@dataclass
class RegistrationImportPreview:
    """Full preview result returned to the admin console and operator CLI."""

    event_id: str
    event_name: str
    filename: str
    file_sha256: str
    create_teams: bool
    team_name_template: str
    total_rows_scanned: int
    blank_rows_skipped: int
    teams: list[TeamPreview] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    anomalies: list[dict[str, Any]] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "event_name": self.event_name,
            "filename": self.filename,
            "file_sha256": self.file_sha256,
            "create_teams": self.create_teams,
            "team_name_template": self.team_name_template,
            "total_rows_scanned": self.total_rows_scanned,
            "blank_rows_skipped": self.blank_rows_skipped,
            "can_commit": len(self.errors) == 0 and len(self.teams) > 0,
            "summary": self.summary,
            "errors": self.errors,
            "anomalies": self.anomalies,
            "teams": [
                {
                    "row_number": t.row_number,
                    "proposed_name": t.proposed_name,
                    "leader_name": next(
                        (m.name for m in t.members if m.is_lead),
                        t.members[0].name if t.members else "",
                    ),
                    "member_count": len(t.members),
                    "existing_team_id": t.existing_team_id,
                    "team_status": t.team_status,
                    "declared_team_size": t.declared_team_size,
                    "declared_team_size_raw": t.declared_team_size_raw,
                    "timestamp": t.timestamp,
                    "payment_screenshot_url": t.payment_screenshot_url,
                    "transaction_id": t.transaction_id,
                    "errors": t.errors,
                    "anomalies": t.anomalies,
                    "members": [
                        {
                            "row_number": m.row_number,
                            "name": m.name,
                            "registration_id": m.registration_id,
                            "email": m.email,
                            "is_lead": m.is_lead,
                            "has_email": m.has_email,
                            "email_is_synthetic": m.email_is_synthetic,
                            "status": m.status,
                            "existing_user_id": m.existing_user_id,
                            "existing_team_id": m.existing_team_id,
                            "notes": m.notes,
                        }
                        for m in t.members
                    ],
                }
                for t in self.teams
            ],
        }


def _parse_declared_team_size(raw_size: str) -> int | None:
    """Extract integer team size (1, 2, 3, 4) from strings like 'Quadra (4): ...'."""
    if not raw_size:
        return None
    match = re.search(r"\((\d+)\)", raw_size)
    if match:
        try:
            return int(match.group(1))
        except ValueError:
            return None
    low = raw_size.lower()
    for word, size in (("solo", 1), ("duo", 2), ("trio", 3), ("quadra", 4)):
        if word in low:
            return size
    return None


def _read_zip_member(zf: zipfile.ZipFile, name: str) -> bytes:
    """Read one archive member, refusing members that expand past the cap."""
    info = zf.getinfo(name)
    if info.file_size > MAX_XLSX_UNCOMPRESSED_BYTES:
        raise ApiError(
            "VALIDATION_ERROR",
            details={
                "file": f"Workbook member {name} expands to {info.file_size} bytes, over the "
                f"{MAX_XLSX_UNCOMPRESSED_BYTES // (1024 * 1024)} MiB import limit."
            },
        )
    return zf.read(name)


def _read_xlsx_shared_strings(zf: zipfile.ZipFile) -> list[str]:
    """Read xl/sharedStrings.xml if present."""
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    # Staff-only, step-up-gated upload; the member is size-bounded above and
    # ElementTree resolves no external entities.
    root = ET.fromstring(_read_zip_member(zf, "xl/sharedStrings.xml"))  # nosec B314
    strings: list[str] = []
    for si in root.findall("s:si", _XML_NS):
        parts = [t.text or "" for t in si.findall(".//s:t", _XML_NS)]
        strings.append("".join(parts))
    return strings


def _read_xlsx_sheet_rows(zf: zipfile.ZipFile, shared_strings: list[str]) -> list[tuple[int, dict[int, str]]]:
    """Read worksheet XML rows into (1-based row number, {1-based col index: clean string})."""
    sheet_paths = sorted(
        name for name in zf.namelist() if name.startswith("xl/worksheets/sheet") and name.endswith(".xml")
    )
    if not sheet_paths:
        raise ApiError("VALIDATION_ERROR", details={"file": "No worksheet found in .xlsx archive."})

    # Same bounded, staff-only workbook input as sharedStrings.
    sheet_root = ET.fromstring(_read_zip_member(zf, sheet_paths[0]))  # nosec B314
    parsed_rows: list[tuple[int, dict[int, str]]] = []
    for row_el in sheet_root.findall(".//s:row", _XML_NS):
        r_attr = row_el.attrib.get("r")
        try:
            row_num = int(r_attr) if r_attr else len(parsed_rows) + 1
        except ValueError:
            row_num = len(parsed_rows) + 1

        row_cells: dict[int, str] = {}
        for c_el in row_el.findall("s:c", _XML_NS):
            ref = c_el.attrib.get("r", "")
            col_letters = "".join(ch for ch in ref if ch.isalpha())
            col_idx = _col_letters_to_index(col_letters)
            if col_idx <= 0:
                continue
            ctype = c_el.attrib.get("t", "")
            v_el = c_el.find("s:v", _XML_NS)
            is_el = c_el.find("s:is", _XML_NS)
            raw_val: str | None = None
            if ctype == "s" and v_el is not None and v_el.text is not None:
                try:
                    s_idx = int(v_el.text)
                    raw_val = shared_strings[s_idx] if 0 <= s_idx < len(shared_strings) else ""
                except ValueError:
                    raw_val = ""
            elif ctype == "inlineStr" and is_el is not None:
                raw_val = "".join(t.text or "" for t in is_el.findall(".//s:t", _XML_NS))
            elif v_el is not None and v_el.text is not None:
                raw_val = v_el.text

            if raw_val is not None:
                cleaned = _format_raw_cell(raw_val, col_idx)
                if cleaned:
                    row_cells[col_idx] = cleaned

        if row_cells:
            parsed_rows.append((row_num, row_cells))

    return parsed_rows


def parse_registration_xlsx(data: bytes, filename: str = "registrations.xlsx") -> tuple[list[ParsedTeamRow], int]:
    """Parse raw .xlsx bytes into structured ``ParsedTeamRow`` objects.

    Returns ``(team_rows, blank_rows_skipped)``. Raises ``ApiError`` on invalid
    or oversized input. One row per team; member names + registration numbers
    are collected across the Solo/Duo/Trio/Quadra grid and de-duplicated.
    """
    if not data:
        raise ApiError("VALIDATION_ERROR", details={"file": "Uploaded file is empty."})
    if len(data) > MAX_XLSX_BYTES:
        raise ApiError(
            "VALIDATION_ERROR",
            details={"file": f"File exceeds the {MAX_XLSX_BYTES // (1024 * 1024)} MiB limit."},
        )
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise ApiError("VALIDATION_ERROR", details={"file": "File is not a valid .xlsx workbook."})

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            shared_strings = _read_xlsx_shared_strings(zf)
            raw_rows = _read_xlsx_sheet_rows(zf, shared_strings)
    except (zipfile.BadZipFile, ET.ParseError, KeyError) as exc:
        raise ApiError("VALIDATION_ERROR", details={"file": f"Corrupt .xlsx workbook: {exc}"}) from None

    if not raw_rows:
        raise ApiError("VALIDATION_ERROR", details={"file": "Workbook contains no rows."})

    team_rows: list[ParsedTeamRow] = []
    blank_rows_skipped = 0

    for row_num, cells in raw_rows:
        # Skip the header row (first cell 'Timestamp', leader-name header 'Name').
        if row_num == 1:
            continue
        first_cell = cells.get(1, "").strip().lower()
        if first_cell == "timestamp" and cells.get(LEADER_NAME_COLUMN, "").strip().lower() == "name":
            continue

        leader_name = normalize_name(cells.get(LEADER_NAME_COLUMN, ""))
        leader_reg = normalize_reg_no(cells.get(LEADER_REG_COLUMN, ""))
        leader_email = (
            cells.get(LEADER_EMAIL_COLUMN, "").strip() or cells.get(LEADER_EMAIL_ALT_COLUMN, "").strip()
        ).lower()
        declared_raw = cells.get(TEAM_SIZE_COLUMN, "").strip()
        declared_size = _parse_declared_team_size(declared_raw)
        pay_url = cells.get(PAYMENT_SCREENSHOT_COLUMN, "").strip()
        txn_id = cells.get(TRANSACTION_ID_COLUMN, "").strip()
        timestamp = cells.get(1, "").strip()

        # Candidate (name, reg_no, source_col) slots in Google Forms order:
        # top-level leader first, then every section pair; de-duplicate below.
        candidate_slots: list[tuple[str, str, str]] = [
            (leader_name, leader_reg, "top-level"),
            *(
                (
                    normalize_name(cells.get(name_col, "")),
                    normalize_reg_no(cells.get(reg_col, "")),
                    _pair_letters(name_col, reg_col),
                )
                for name_col, reg_col in MEMBER_SLOT_COLUMNS
            ),
        ]

        deduped: list[ParsedMember] = []
        by_reg: dict[str, int] = {}
        by_name: dict[str, int] = {}

        for name_val, reg_val, src_col in candidate_slots:
            if not name_val and not reg_val:
                continue
            key_reg = reg_val.lower()
            key_name = name_val.lower()
            if key_reg and key_reg in by_reg:
                # Same person listed twice (top-level + section); keep first.
                continue
            if key_name and key_name in by_name:
                # Same name again: the top-level leader row is always asked and
                # may omit the registration number that the section repeats.
                # Merge only while one side has no registration number; two
                # members with the same name and DIFFERENT numbers stay distinct.
                prev_idx = by_name[key_name]
                prev_reg = deduped[prev_idx].registration_id.lower()
                if not key_reg or not prev_reg:
                    if key_reg and not prev_reg:
                        deduped[prev_idx].registration_id = reg_val
                        by_reg[key_reg] = prev_idx
                    continue
            idx = len(deduped)
            deduped.append(
                ParsedMember(
                    name=name_val,
                    registration_id=reg_val,
                    email=leader_email if idx == 0 else "",
                    source_column=src_col,
                )
            )
            if key_reg:
                by_reg[key_reg] = idx
            if key_name:
                by_name[key_name] = idx

        if not deduped:
            # No valid member name/reg anywhere on the row. Surface rather than abort,
            # but a row with no usable member identity cannot produce a team; the
            # caller records an error. Here we skip it as a blank/partial row.
            if not leader_name and not leader_reg and not declared_raw and not pay_url and not txn_id:
                blank_rows_skipped += 1
                continue
            # A row with response data but no usable member identity: emit an
            # empty-member marker team so the caller can surface an anomaly
            # without killing the rest of the import.
            team_rows.append(
                ParsedTeamRow(
                    row_number=row_num,
                    timestamp=timestamp,
                    declared_team_size=declared_size,
                    declared_team_size_raw=declared_raw,
                    payment_screenshot_url=pay_url,
                    transaction_id=txn_id,
                    leader_email=leader_email,
                    members=[],
                )
            )
            continue

        # Lead = first member (top-level leader when present, else first section member).
        deduped[0].is_lead = True

        team_rows.append(
            ParsedTeamRow(
                row_number=row_num,
                timestamp=timestamp,
                declared_team_size=declared_size,
                declared_team_size_raw=declared_raw,
                payment_screenshot_url=pay_url,
                transaction_id=txn_id,
                leader_email=leader_email,
                members=deduped,
            )
        )

    if not team_rows:
        raise ApiError("VALIDATION_ERROR", details={"file": "No team registration rows found in the workbook."})

    return team_rows, blank_rows_skipped


def _col_letters(col_idx: int) -> str:
    """1-based column index -> Excel column letters."""
    out = ""
    n = col_idx
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out = chr(65 + rem) + out
    return out


def _pair_letters(name_col: int, reg_col: int) -> str:
    return f"{_col_letters(name_col)}/{_col_letters(reg_col)}"


def render_team_name(template: str, index_1based: int, leader_name: str, leader_reg: str) -> str:
    """Render a team name from ``team_name_template``."""
    safe_leader = re.sub(r"\s+", " ", leader_name or leader_reg or f"Team {index_1based}").strip()
    if len(safe_leader) > 60:
        safe_leader = safe_leader[:57].rstrip() + "..."
    try:
        candidate = template.format(n=index_1based, leader=safe_leader, reg_no=leader_reg)
    except (KeyError, IndexError, ValueError):
        candidate = DEFAULT_TEAM_NAME_TEMPLATE.format(n=index_1based, leader=safe_leader, reg_no=leader_reg)
    candidate = " ".join(candidate.split())
    if len(candidate) < 2:
        return f"Team {index_1based:02d} - {safe_leader}"[:120]
    return candidate[:120]


def validate_team_name_template(template: str) -> str:
    """Reject templates referencing unknown fields or unbounded format specs."""
    if len(template) > 200:
        raise ApiError(
            "VALIDATION_ERROR",
            details={"team_name_template": "Template is too long (max 200 characters)."},
        )
    fields = re.findall(r"\{([a-zA-Z_][a-zA-Z0-9_]*)", template)
    unknown = sorted(set(fields) - TEMPLATE_KEYS)
    if unknown:
        raise ApiError(
            "VALIDATION_ERROR",
            details={
                "team_name_template": f"Unknown placeholder(s): {', '.join(unknown)}. Use {{n}}, {{leader}}, {{reg_no}}."
            },
        )
    # A format spec like {n:999999999} would allocate a huge padding string;
    # the only spec this template needs is zero-padded {n:02d}.
    for expr in re.findall(r"\{([^{}]*)\}", template):
        parts = expr.split("!", 1)
        tail = parts[1] if len(parts) == 2 else parts[0]
        _, _, spec = tail.partition(":")
        if spec and not re.fullmatch(r"0?\d{0,2}d", spec):
            raise ApiError(
                "VALIDATION_ERROR",
                details={"team_name_template": "Only zero-padded integer format specs such as {n:02d} are supported."},
            )
    try:
        template.format(n=1, leader="X", reg_no="Y")
    except (KeyError, IndexError, ValueError) as exc:
        raise ApiError("VALIDATION_ERROR", details={"team_name_template": f"Invalid template: {exc}"}) from None
    return template


def build_registration_import_preview(
    session: Session,
    event_id: str,
    tenant_id: str,
    data: bytes,
    filename: str = "registrations.xlsx",
    options: RegistrationImportOptions | None = None,
) -> RegistrationImportPreview:
    """Validate parsed ``.xlsx`` bytes against the target event and return a preview."""
    opts = options or RegistrationImportOptions()
    validate_team_name_template(opts.team_name_template)
    event = require_event_in_tenant(session, event_id, tenant_id)
    if str(event["status"]) in CLOSED_EVENT_STATUSES:
        raise ApiError(
            "VALIDATION_ERROR",
            details={"event_id": f"Event is {event['status']} and cannot accept registration imports."},
        )
    event_tenant_id = str(event["tenant_id"])

    file_sha256 = hashlib.sha256(data).hexdigest()
    parsed_rows, blank_rows_skipped = parse_registration_xlsx(data, filename=filename)

    # Load existing teams for this event
    existing_teams_by_lower: dict[str, dict[str, Any]] = {}
    for row in session.execute(
        text("SELECT id, name FROM app.teams WHERE event_id = CAST(:e AS uuid)"),
        {"e": event_id},
    ).mappings():
        existing_teams_by_lower[str(row["name"]).strip().lower()] = dict(row)

    # Load existing users in the tenant by lower(email)
    existing_users_by_email: dict[str, dict[str, Any]] = {}
    for row in session.execute(
        text(
            "SELECT id, email, name, role, password_hash FROM app.users "
            "WHERE tenant_id = CAST(:t AS uuid) AND lower(email) IS NOT NULL"
        ),
        {"t": event_tenant_id},
    ).mappings():
        existing_users_by_email[str(row["email"]).lower()] = dict(row)

    # Load existing memberships in this event: user_id -> team_id
    existing_membership_by_user: dict[str, dict[str, Any]] = {}
    for row in session.execute(
        text(
            "SELECT tm.user_id, tm.team_id, tm.is_lead, t.name AS team_name "
            "FROM app.team_members tm JOIN app.teams t ON t.id = tm.team_id "
            "WHERE t.event_id = CAST(:e AS uuid)"
        ),
        {"e": event_id},
    ).mappings():
        existing_membership_by_user[str(row["user_id"])] = dict(row)

    current_team_count = int(
        session.execute(
            text("SELECT count(*) FROM app.teams WHERE event_id = CAST(:e AS uuid)"), {"e": event_id}
        ).scalar_one()
    )
    max_teams = int(event["max_teams"])
    max_participants = int(event["max_participants"])
    max_team_members = int(settings.max_team_members)

    preview = RegistrationImportPreview(
        event_id=event_id,
        event_name=str(event["name"]),
        filename=filename,
        file_sha256=file_sha256,
        create_teams=opts.create_teams,
        team_name_template=opts.team_name_template,
        total_rows_scanned=len(parsed_rows),
        blank_rows_skipped=blank_rows_skipped,
    )

    seen_reg_across_teams: dict[str, int] = {}
    seen_email_in_file: dict[str, int] = {}
    proposed_name_rows: dict[str, int] = {}
    teams_to_create_count = 0
    teams_existing_count = 0
    participants_to_create_count = 0
    participants_existing_count = 0
    participants_already_in_team_count = 0
    participants_missing_email_count = 0
    participants_synthetic_email_count = 0
    total_parsed_members = 0

    for idx, parsed_row in enumerate(parsed_rows, start=1):
        leader = parsed_row.members[0] if parsed_row.members else None
        leader_name = leader.name if leader else ""
        leader_reg = leader.registration_id if leader else ""
        proposed_name = render_team_name(opts.team_name_template, idx, leader_name, leader_reg)
        norm_proposed = proposed_name.strip().lower()
        existing_team = existing_teams_by_lower.get(norm_proposed)
        existing_team_id = str(existing_team["id"]) if existing_team else None

        team_prev = TeamPreview(
            row_number=parsed_row.row_number,
            proposed_name=proposed_name,
            existing_team_id=existing_team_id,
            team_status="existing" if existing_team else ("to_create" if opts.create_teams else "error"),
            declared_team_size=parsed_row.declared_team_size,
            declared_team_size_raw=parsed_row.declared_team_size_raw,
            timestamp=parsed_row.timestamp,
            payment_screenshot_url=parsed_row.payment_screenshot_url,
            transaction_id=parsed_row.transaction_id,
        )

        # Two response rows must never render to the same team name: the commit
        # would create two same-named teams, and a re-run would then match both
        # rows to the first team and merge the members. The default template
        # includes {n}, so this only fires on a custom template without it.
        first_row_with_name = proposed_name_rows.get(norm_proposed)
        if first_row_with_name is not None:
            msg = (
                f"Row {parsed_row.row_number}: proposed team name {proposed_name!r} is also produced by "
                f"row {first_row_with_name}; make the template unique (for example include {{n}})."
            )
            team_prev.team_status = "error"
            team_prev.errors.append(msg)
            preview.errors.append({"row_number": parsed_row.row_number, "code": "TEAM_NAME_COLLISION", "message": msg})
        else:
            proposed_name_rows[norm_proposed] = parsed_row.row_number

        # --- no usable member identity on this row ---
        if not parsed_row.members:
            msg = (
                f"Row {parsed_row.row_number}: response data present but no valid member name "
                f"or registration number; no team can be created."
            )
            team_prev.team_status = "error"
            team_prev.errors.append(msg)
            preview.errors.append({"row_number": parsed_row.row_number, "code": "NO_MEMBER_IDENTITY", "message": msg})
            preview.anomalies.append(
                {"row_number": parsed_row.row_number, "code": "NO_MEMBER_IDENTITY", "message": msg}
            )
            preview.teams.append(team_prev)
            continue

        if existing_team is None:
            if team_prev.team_status != "error":
                if not opts.create_teams:
                    msg = f"Row {parsed_row.row_number}: team {proposed_name!r} does not exist and create_teams is disabled."
                    team_prev.errors.append(msg)
                    preview.errors.append({"row_number": parsed_row.row_number, "code": "UNKNOWN_TEAM", "message": msg})
                elif current_team_count + teams_to_create_count >= max_teams:
                    msg = f"Row {parsed_row.row_number}: event team cap ({max_teams}) would be exceeded by {proposed_name!r}."
                    team_prev.errors.append(msg)
                    preview.errors.append(
                        {"row_number": parsed_row.row_number, "code": "TEAM_CAP_EXCEEDED", "message": msg}
                    )
                else:
                    teams_to_create_count += 1
        elif team_prev.team_status != "error":
            teams_existing_count += 1

        if parsed_row.declared_team_size is not None and parsed_row.declared_team_size != len(parsed_row.members):
            note = (
                f"Row {parsed_row.row_number} ({proposed_name}): declared team size is "
                f"{parsed_row.declared_team_size} ({parsed_row.declared_team_size_raw}) but "
                f"{len(parsed_row.members)} unique member(s) were parsed."
            )
            team_prev.anomalies.append(note)
            preview.anomalies.append(
                {
                    "row_number": parsed_row.row_number,
                    "team_name": proposed_name,
                    "code": "TEAM_SIZE_MISMATCH",
                    "message": note,
                }
            )

        if len(parsed_row.members) > max_team_members:
            msg = (
                f"Row {parsed_row.row_number} ({proposed_name}): {len(parsed_row.members)} members exceeds "
                f"the per-team cap ({max_team_members})."
            )
            team_prev.errors.append(msg)
            preview.errors.append(
                {
                    "row_number": parsed_row.row_number,
                    "team_name": proposed_name,
                    "code": "TEAM_MEMBER_CAP_EXCEEDED",
                    "message": msg,
                }
            )

        for member in parsed_row.members:
            total_parsed_members += 1
            is_lead = member.is_lead
            raw_member_email = member.email.strip().lower()
            has_email = bool(raw_member_email)

            member_prev = MemberPreview(
                row_number=parsed_row.row_number,
                name=member.name,
                registration_id=member.registration_id,
                email=raw_member_email,
                is_lead=is_lead,
                has_email=has_email,
                email_is_synthetic=False,
                status="to_create",
            )

            if not member.name and member.registration_id:
                msg = (
                    f"Row {parsed_row.row_number} ({proposed_name}): member with registration ID "
                    f"{member.registration_id!r} has no name."
                )
                member_prev.status = "error"
                member_prev.notes.append(msg)
                team_prev.errors.append(msg)
                preview.errors.append(
                    {
                        "row_number": parsed_row.row_number,
                        "team_name": proposed_name,
                        "registration_id": member.registration_id,
                        "code": "MISSING_NAME",
                        "message": msg,
                    }
                )
                team_prev.members.append(member_prev)
                continue

            if not member.registration_id:
                note = f"Member {member.name!r} in {proposed_name} (row {parsed_row.row_number}) has no registration number."
                member_prev.notes.append(note)
                team_prev.anomalies.append(note)
                preview.anomalies.append(
                    {
                        "row_number": parsed_row.row_number,
                        "team_name": proposed_name,
                        "member_name": member.name,
                        "code": "MISSING_REG_NO",
                        "message": note,
                    }
                )

            reg_key = member.registration_id.lower()
            if reg_key and reg_key in seen_reg_across_teams:
                prev_row = seen_reg_across_teams[reg_key]
                if prev_row != parsed_row.row_number:
                    msg = (
                        f"Row {parsed_row.row_number} ({proposed_name}): registration ID {member.registration_id!r} "
                        f"({member.name}) already appeared in row {prev_row}."
                    )
                    member_prev.status = "error"
                    member_prev.notes.append(msg)
                    team_prev.errors.append(msg)
                    preview.errors.append(
                        {
                            "row_number": parsed_row.row_number,
                            "team_name": proposed_name,
                            "registration_id": member.registration_id,
                            "code": "DUPLICATE_REG_NO",
                            "message": msg,
                        }
                    )
                    team_prev.members.append(member_prev)
                    continue
            elif reg_key:
                seen_reg_across_teams[reg_key] = parsed_row.row_number

            # --- email resolution ---
            resolved_email = ""
            if has_email:
                if is_valid_email(raw_member_email):
                    resolved_email = raw_member_email
                else:
                    note = (
                        f"Row {parsed_row.row_number} ({proposed_name}): invalid email {raw_member_email!r} "
                        f"for {member.name}; a synthetic address will be assigned."
                    )
                    member_prev.notes.append(note)
                    team_prev.anomalies.append(note)
                    preview.anomalies.append(
                        {
                            "row_number": parsed_row.row_number,
                            "team_name": proposed_name,
                            "member_name": member.name,
                            "email": raw_member_email,
                            "code": "INVALID_EMAIL",
                            "message": note,
                        }
                    )

            if not resolved_email:
                if not has_email:
                    participants_missing_email_count += 1
                    note = (
                        f"Member {member.name} ({member.registration_id or 'no reg no'}) in {proposed_name} "
                        f"(row {parsed_row.row_number}) has no email address; a synthetic "
                        f"@{opts.synthetic_email_domain} address will be assigned."
                    )
                    member_prev.notes.append(note)
                    team_prev.anomalies.append(note)
                    preview.anomalies.append(
                        {
                            "row_number": parsed_row.row_number,
                            "team_name": proposed_name,
                            "member_name": member.name,
                            "registration_id": member.registration_id,
                            "code": "MISSING_EMAIL",
                            "message": note,
                        }
                    )
                if opts.require_all_members_have_email:
                    strict_note = (
                        f"Member {member.name} ({member.registration_id or 'no reg no'}) in {proposed_name} "
                        f"(row {parsed_row.row_number}) has no valid email address."
                    )
                    member_prev.status = "error"
                    team_prev.errors.append(strict_note)
                    preview.errors.append(
                        {
                            "row_number": parsed_row.row_number,
                            "team_name": proposed_name,
                            "member_name": member.name,
                            "code": "MISSING_EMAIL_STRICT",
                            "message": strict_note,
                        }
                    )
                    team_prev.members.append(member_prev)
                    continue
                # Synthetic deterministic address.
                resolved_email = synthetic_email_for(
                    member.registration_id,
                    member.name,
                    total_parsed_members,
                    domain=opts.synthetic_email_domain,
                )
                member_prev.email_is_synthetic = True
                participants_synthetic_email_count += 1
                member_prev.notes.append(f"Synthetic email assigned: {resolved_email}")
                preview.anomalies.append(
                    {
                        "row_number": parsed_row.row_number,
                        "team_name": proposed_name,
                        "member_name": member.name,
                        "registration_id": member.registration_id,
                        "code": "SYNTHETIC_EMAIL",
                        "message": f"Assigned synthetic address {resolved_email}.",
                    }
                )

            member_prev.email = resolved_email

            if resolved_email in seen_email_in_file:
                prev_row = seen_email_in_file[resolved_email]
                if prev_row != parsed_row.row_number:
                    msg = (
                        f"Row {parsed_row.row_number} ({proposed_name}): email {resolved_email!r} "
                        f"already appeared in row {prev_row}."
                    )
                    member_prev.status = "error"
                    member_prev.notes.append(msg)
                    team_prev.errors.append(msg)
                    preview.errors.append(
                        {
                            "row_number": parsed_row.row_number,
                            "team_name": proposed_name,
                            "email": resolved_email,
                            "code": "DUPLICATE_EMAIL_IN_FILE",
                            "message": msg,
                        }
                    )
                    team_prev.members.append(member_prev)
                    continue
            else:
                seen_email_in_file[resolved_email] = parsed_row.row_number

            existing_user = existing_users_by_email.get(resolved_email)
            if existing_user is not None:
                member_prev.existing_user_id = str(existing_user["id"])
                if str(existing_user["role"]) != "participant":
                    msg = (
                        f"Row {parsed_row.row_number} ({proposed_name}): email {resolved_email!r} "
                        f"belongs to a {existing_user['role']} account."
                    )
                    member_prev.status = "error"
                    member_prev.notes.append(msg)
                    team_prev.errors.append(msg)
                    preview.errors.append(
                        {
                            "row_number": parsed_row.row_number,
                            "team_name": proposed_name,
                            "email": resolved_email,
                            "code": "NON_PARTICIPANT_ACCOUNT",
                            "message": msg,
                        }
                    )
                    team_prev.members.append(member_prev)
                    continue

                existing_membership = existing_membership_by_user.get(str(existing_user["id"]))
                if existing_membership is not None:
                    member_prev.existing_team_id = str(existing_membership["team_id"])
                    if existing_team_id is not None and str(existing_membership["team_id"]) == existing_team_id:
                        member_prev.status = "already_in_team"
                        participants_already_in_team_count += 1
                    else:
                        msg = (
                            f"Row {parsed_row.row_number} ({proposed_name}): participant {resolved_email!r} "
                            f"already belongs to team {existing_membership['team_name']!r} in this event."
                        )
                        member_prev.status = "error"
                        member_prev.notes.append(msg)
                        team_prev.errors.append(msg)
                        preview.errors.append(
                            {
                                "row_number": parsed_row.row_number,
                                "team_name": proposed_name,
                                "email": resolved_email,
                                "code": "PARTICIPANT_IN_OTHER_TEAM",
                                "message": msg,
                            }
                        )
                        team_prev.members.append(member_prev)
                        continue
                else:
                    member_prev.status = "existing_user"
                    participants_existing_count += 1
            else:
                member_prev.status = "to_create"
                participants_to_create_count += 1

            team_prev.members.append(member_prev)

        preview.teams.append(team_prev)

    current_participant_count = int(
        session.execute(
            text(
                "SELECT count(DISTINCT tm.user_id) FROM app.team_members tm "
                "JOIN app.teams t ON t.id = tm.team_id WHERE t.event_id = CAST(:e AS uuid)"
            ),
            {"e": event_id},
        ).scalar_one()
    )
    # Both brand-new accounts AND existing tenant accounts that are not yet in
    # this event end up as event participants after the import, so both count
    # toward max_participants (members already in a team are already counted).
    projected_participants = current_participant_count + participants_to_create_count + participants_existing_count

    if projected_participants > max_participants:
        msg = f"Import would bring event participants to {projected_participants}, exceeding cap {max_participants}."
        preview.errors.append({"code": "PARTICIPANT_CAP_EXCEEDED", "message": msg})

    preview.summary = {
        "total_rows": preview.total_rows_scanned,
        "blank_rows_skipped": blank_rows_skipped,
        "teams_total": len(preview.teams),
        "teams_to_create": teams_to_create_count,
        "teams_existing": teams_existing_count,
        "participants_total": total_parsed_members,
        "participants_to_create": participants_to_create_count,
        "participants_existing": participants_existing_count,
        "participants_already_in_team": participants_already_in_team_count,
        "participants_missing_email": participants_missing_email_count,
        "participants_synthetic_email": participants_synthetic_email_count,
        "error_count": len(preview.errors),
        "anomaly_count": len(preview.anomalies),
        "capacity": {
            "current_teams": current_team_count,
            "projected_teams": current_team_count + teams_to_create_count,
            "max_teams": max_teams,
            "current_participants": current_participant_count,
            "projected_participants": projected_participants,
            "max_participants": max_participants,
        },
    }
    return preview


def commit_registration_import(
    session: Session,
    event_id: str,
    tenant_id: str,
    actor_id: str,
    actor_role: str,
    request_id: str,
    data: bytes,
    filename: str = "registrations.xlsx",
    options: RegistrationImportOptions | None = None,
    expected_sha256: str | None = None,
) -> dict[str, Any]:
    """Atomically create teams, passwordless participant accounts and memberships.

    Locks the event row ``FOR UPDATE`` and re-runs ``build_registration_import_preview``
    inside the same transaction so concurrent mutations cannot race the commit.
    Safe and idempotent to re-run; the caller's transaction commits or rolls
    back the whole import as one unit.
    """
    opts = options or RegistrationImportOptions()
    ev_lock = session.execute(
        text("SELECT id FROM app.events WHERE id = CAST(:e AS uuid) FOR UPDATE"),
        {"e": event_id},
    ).first()
    if ev_lock is None:
        raise ApiError("NOT_FOUND")

    preview = build_registration_import_preview(
        session,
        event_id=event_id,
        tenant_id=tenant_id,
        data=data,
        filename=filename,
        options=opts,
    )

    if expected_sha256 and expected_sha256.lower() != preview.file_sha256:
        raise ApiError(
            "VALIDATION_ERROR",
            details={"file_sha256": "File contents changed since preview; re-run preview before committing."},
        )

    if preview.errors:
        raise ApiError(
            "VALIDATION_ERROR",
            details={"errors": preview.errors[:20], "error_count": len(preview.errors)},
        )

    event_tenant_id = _lookup_tenant_id(session, event_id)

    teams_created: list[dict[str, Any]] = []
    teams_reused: list[dict[str, Any]] = []
    participants_created: list[dict[str, Any]] = []
    participants_reused: list[dict[str, Any]] = []

    for team_prev in preview.teams:
        team_id = team_prev.existing_team_id
        if team_prev.team_status == "to_create":
            team_id = str(uuid7())
            join_code = secrets.token_hex(4).upper()
            # The template-derived name is provisional: the team leader may
            # confirm or replace it on first login (migration 0038).
            session.execute(
                text(
                    "INSERT INTO app.teams (id, event_id, name, join_code, name_provisional) "
                    "VALUES (CAST(:id AS uuid), CAST(:e AS uuid), :name, :jc, true)"
                ),
                {"id": team_id, "e": event_id, "name": team_prev.proposed_name, "jc": join_code},
            )
            teams_created.append({"team_id": team_id, "name": team_prev.proposed_name, "join_code": join_code})
        else:
            teams_reused.append({"team_id": team_id, "name": team_prev.proposed_name})

        assert team_id is not None
        for member_prev in team_prev.members:
            if member_prev.status == "error":
                continue

            user_id = member_prev.existing_user_id
            if member_prev.status == "to_create":
                user_id = str(uuid7())
                session.execute(
                    text(
                        "INSERT INTO app.users "
                        "(id, tenant_id, email, name, role, password_hash, registration_id) "
                        "VALUES (CAST(:id AS uuid), CAST(:tenant AS uuid), :email, :name, "
                        "'participant', NULL, :registration_id)"
                    ),
                    {
                        "id": user_id,
                        "tenant": event_tenant_id,
                        "email": member_prev.email,
                        "name": (member_prev.name or member_prev.email)[:160],
                        "registration_id": (member_prev.registration_id[:64] or None)
                        if member_prev.registration_id
                        else None,
                    },
                )
                participants_created.append(
                    {
                        "user_id": str(user_id),
                        "email": member_prev.email,
                        "name": member_prev.name,
                        "registration_id": member_prev.registration_id,
                        "email_is_synthetic": member_prev.email_is_synthetic,
                        "team_id": str(team_id),
                        "is_lead": member_prev.is_lead,
                    }
                )
            else:
                participants_reused.append(
                    {
                        "user_id": str(user_id),
                        "email": member_prev.email,
                        "name": member_prev.name,
                        "registration_id": member_prev.registration_id,
                        "team_id": str(team_id),
                        "is_lead": member_prev.is_lead,
                        "already_in_team": member_prev.status == "already_in_team",
                    }
                )

            assert user_id is not None
            session.execute(
                text(
                    "INSERT INTO app.team_members (id, team_id, user_id, is_lead) "
                    "VALUES (CAST(:id AS uuid), CAST(:team AS uuid), CAST(:user AS uuid), :is_lead) "
                    "ON CONFLICT (team_id, user_id) DO NOTHING"
                ),
                {"id": str(uuid7()), "team": str(team_id), "user": str(user_id), "is_lead": member_prev.is_lead},
            )
            # Idempotent participant-flow initialization for every member (no-op if present).
            init_participant_flow(session, event_id, str(user_id))

    audit_write(
        session,
        actor_id=actor_id,
        actor_role=actor_role,
        action="registration.imported",
        entity_type="event",
        entity_id=event_id,
        request_id=request_id,
        event_scope=f"event:{event_id}",
        details={
            "filename": filename,
            "file_sha256": preview.file_sha256,
            "create_teams": opts.create_teams,
            "team_name_template": opts.team_name_template,
            "summary": preview.summary,
            "teams_created": len(teams_created),
            "teams_reused": len(teams_reused),
            "participants_created": len(participants_created),
            "participants_reused": len(participants_reused),
            "anomaly_count": len(preview.anomalies),
        },
    )

    return {
        "ok": True,
        "event_id": event_id,
        "filename": filename,
        "file_sha256": preview.file_sha256,
        "summary": preview.summary,
        "teams_created": teams_created,
        "teams_reused": teams_reused,
        "participants_created": participants_created,
        "participants_reused": participants_reused,
        "anomalies": preview.anomalies,
    }


def _lookup_tenant_id(session: Session, event_id: str) -> str:
    """Return the tenant_id that owns ``event_id``."""
    row = session.execute(
        text("SELECT tenant_id FROM app.events WHERE id = CAST(:e AS uuid)"),
        {"e": event_id},
    ).first()
    if row is None:
        raise ApiError("NOT_FOUND")
    return str(row[0])


def convert_registration_xlsx(
    data: bytes,
    filename: str = "registrations.xlsx",
    team_name_template: str = DEFAULT_TEAM_NAME_TEMPLATE,
) -> dict[str, Any]:
    """Pure converter: parse .xlsx bytes into structured JSON + anomalies (no DB).

    Used by the operator CLI in "convert" mode and for inspection. Never
    touches the database or ground truth.
    """
    validate_team_name_template(team_name_template)
    parsed_rows, blank_rows_skipped = parse_registration_xlsx(data, filename=filename)
    file_sha256 = hashlib.sha256(data).hexdigest()

    teams_out: list[dict[str, Any]] = []
    anomalies: list[dict[str, Any]] = []
    seen_reg: dict[str, int] = {}
    seen_email: dict[str, int] = {}
    total_members = 0
    for idx, parsed_row in enumerate(parsed_rows, start=1):
        leader = parsed_row.members[0] if parsed_row.members else None
        proposed_name = render_team_name(
            team_name_template, idx, leader.name if leader else "", leader.registration_id if leader else ""
        )
        members_out: list[dict[str, Any]] = []
        for member in parsed_row.members:
            total_members += 1
            has_email = bool(member.email.strip())
            valid_email = has_email and is_valid_email(member.email.strip().lower())
            synthetic = "" if valid_email else synthetic_email_for(member.registration_id, member.name, total_members)
            resolved = member.email.strip().lower() if synthetic == "" else synthetic
            reg_key = member.registration_id.lower()
            if not reg_key:
                anomalies.append(
                    {
                        "row_number": parsed_row.row_number,
                        "code": "MISSING_REG_NO",
                        "member_name": member.name,
                        "message": "Member has no registration number.",
                    }
                )
            elif reg_key in seen_reg and seen_reg[reg_key] != parsed_row.row_number:
                anomalies.append(
                    {
                        "row_number": parsed_row.row_number,
                        "code": "DUPLICATE_REG_NO",
                        "registration_id": member.registration_id,
                        "message": f"Registration ID {member.registration_id!r} already appeared in row {seen_reg[reg_key]}.",
                    }
                )
            else:
                seen_reg[reg_key] = parsed_row.row_number
            if has_email and not valid_email:
                anomalies.append(
                    {
                        "row_number": parsed_row.row_number,
                        "code": "INVALID_EMAIL",
                        "member_name": member.name,
                        "email": member.email,
                        "message": (f"Member email is invalid; synthetic @{SYNTHETIC_EMAIL_DOMAIN} address assigned."),
                    }
                )
            if not has_email:
                anomalies.append(
                    {
                        "row_number": parsed_row.row_number,
                        "code": "MISSING_EMAIL",
                        "member_name": member.name,
                        "registration_id": member.registration_id,
                        "message": f"Member has no email; synthetic @{SYNTHETIC_EMAIL_DOMAIN} address assigned.",
                    }
                )
            if resolved in seen_email and seen_email[resolved] != parsed_row.row_number:
                anomalies.append(
                    {
                        "row_number": parsed_row.row_number,
                        "code": "DUPLICATE_EMAIL_IN_FILE",
                        "email": resolved,
                        "message": f"Email {resolved!r} already appeared in row {seen_email[resolved]}.",
                    }
                )
            else:
                seen_email[resolved] = parsed_row.row_number
            members_out.append(
                {
                    "name": member.name,
                    "registration_id": member.registration_id,
                    "email": resolved,
                    "email_is_synthetic": bool(synthetic),
                    "is_lead": member.is_lead,
                    "source_column": member.source_column,
                }
            )
        teams_out.append(
            {
                "row_number": parsed_row.row_number,
                "proposed_name": proposed_name,
                "leader_name": leader.name if leader else "",
                "leader_registration_id": leader.registration_id if leader else "",
                "member_count": len(members_out),
                # Team membership in sheet order; the parser always marks the
                # first member as the leader, so the leader is listed first.
                "members_in_order": [
                    {
                        "name": m["name"],
                        "registration_id": m["registration_id"],
                        "is_lead": m["is_lead"],
                    }
                    for m in members_out
                ],
                "declared_team_size": parsed_row.declared_team_size,
                "declared_team_size_raw": parsed_row.declared_team_size_raw,
                "timestamp": parsed_row.timestamp,
                "payment_screenshot_url": parsed_row.payment_screenshot_url,
                "transaction_id": parsed_row.transaction_id,
                "members": members_out,
            }
        )
        if parsed_row.declared_team_size is not None and parsed_row.declared_team_size != len(parsed_row.members):
            anomalies.append(
                {
                    "row_number": parsed_row.row_number,
                    "code": "TEAM_SIZE_MISMATCH",
                    "message": (
                        f"Declared size {parsed_row.declared_team_size} but {len(parsed_row.members)} unique member(s) parsed."
                    ),
                }
            )
        if not parsed_row.members:
            anomalies.append(
                {
                    "row_number": parsed_row.row_number,
                    "code": "NO_MEMBER_IDENTITY",
                    "message": "No usable member identity.",
                }
            )

    return {
        "filename": filename,
        "file_sha256": file_sha256,
        "total_rows_scanned": len(parsed_rows),
        "blank_rows_skipped": blank_rows_skipped,
        "teams_total": len(teams_out),
        "participants_total": total_members,
        "anomalies": anomalies,
        "teams": teams_out,
    }
