"""Bulk participant import parsing and validation (ADM-GAP-03).

Pure, DB-free helpers that turn an uploaded CSV into a structured, validated
preview. The DB-dependent enrichment (existing accounts, existing team names,
capacity impact) and the actual commit live in ``routers/admin.py``; keeping the
parser pure makes the tricky parts (UTF-8 BOM, quoted commas, newline variants,
header validation, per-row field checks, in-file duplicate detection) unit
testable without a database.

Normalized schema (version 1):

    email,name,team_name[,team_size]

- ``email`` is the login identity and is required for every row.
- ``name`` is the participant display name (2..160 chars after strip).
- ``team_name`` groups rows into a team (2..120 chars after strip).
- ``team_size`` is optional, informational only (Solo/Duo/Quadra); the server
  enforces the real per-team cap from ``settings.max_team_members``.

The file MUST NOT contain passwords, hashes, tokens or other credentials; the
parser rejects a header that looks like a credential column.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field

# Field length ceilings mirror the users/teams columns so the preview matches
# what the DB will accept (models_app: email 320, name 160, team name 120).
MAX_EMAIL_LEN = 320
MAX_NAME_LEN = 160
MAX_TEAM_NAME_LEN = 120
MAX_TEAM_SIZE_LEN = 40

# A pragmatic email shape check (not RFC-exhaustive): the commit still relies
# on the DB + pydantic EmailStr, but the preview must flag obvious garbage.
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Header names that must never appear (credentials must not travel in the file).
_FORBIDDEN_HEADER_TOKENS = ("password", "passwd", "hash", "token", "secret", "credential")

REQUIRED_HEADERS = ("email", "name", "team_name")
OPTIONAL_HEADERS = ("team_size",)


@dataclass
class ImportRow:
    row_number: int  # 1-based data row (header is row 0)
    email: str
    name: str
    team_name: str
    team_size: str = ""
    error_code: str | None = None  # set when the row is invalid


@dataclass
class ParseResult:
    headers: list[str] = field(default_factory=list)
    rows: list[ImportRow] = field(default_factory=list)
    # fatal (whole-file) error code, e.g. MISSING_HEADERS / TOO_MANY_ROWS
    fatal_error: str | None = None
    fatal_detail: str | None = None

    @property
    def ok(self) -> bool:
        return self.fatal_error is None

    @property
    def valid_rows(self) -> list[ImportRow]:
        return [r for r in self.rows if r.error_code is None]

    @property
    def invalid_rows(self) -> list[ImportRow]:
        return [r for r in self.rows if r.error_code is not None]


def _norm_header(value: str) -> str:
    return value.strip().lstrip("\ufeff").strip().lower()


def parse_csv(
    text: str,
    *,
    max_rows: int,
    max_bytes: int | None = None,
) -> ParseResult:
    """Parse and validate a normalized participant CSV.

    ``max_rows`` bounds the data-row count (fail closed with TOO_MANY_ROWS).
    ``max_bytes`` optionally bounds the raw input size (FILE_TOO_LARGE).
    Never raises on malformed input; problems are reported on the result.
    """
    if max_bytes is not None and len(text.encode("utf-8")) > max_bytes:
        return ParseResult(fatal_error="FILE_TOO_LARGE", fatal_detail="The file exceeds the size limit.")

    # utf-8-sig transparently strips a leading BOM if present.
    stream = io.StringIO(text, newline="")
    reader = csv.reader(stream)
    try:
        raw_header = next(reader)
    except StopIteration:
        return ParseResult(fatal_error="EMPTY_FILE", fatal_detail="The file is empty.")

    headers = [_norm_header(h) for h in raw_header]
    header_set = set(headers)

    missing = [h for h in REQUIRED_HEADERS if h not in header_set]
    if missing:
        return ParseResult(
            headers=headers,
            fatal_error="MISSING_HEADERS",
            fatal_detail=f"Missing required column(s): {', '.join(missing)}.",
        )

    forbidden = [h for h in headers if any(tok in h for tok in _FORBIDDEN_HEADER_TOKENS)]
    if forbidden:
        return ParseResult(
            headers=headers,
            fatal_error="CREDENTIAL_COLUMN",
            fatal_detail=f"The file must not contain credential columns: {', '.join(sorted(set(forbidden)))}.",
        )

    idx = {h: headers.index(h) for h in headers}
    seen_emails: set[str] = set()
    rows: list[ImportRow] = []
    data_count = 0

    for row_number, raw in enumerate(reader, start=1):
        # Skip fully blank lines (common trailing newline in exports) BEFORE
        # applying the row limit, so a trailing blank line never trips it.
        if not raw or all((c or "").strip() == "" for c in raw):
            continue
        data_count += 1
        if data_count > max_rows:
            return ParseResult(
                headers=headers,
                rows=rows,
                fatal_error="TOO_MANY_ROWS",
                fatal_detail=f"The file exceeds the {max_rows}-row limit.",
            )

        def cell(row: list[str], name: str) -> str:
            i = idx.get(name)
            if i is None or i >= len(row):
                return ""
            return (row[i] or "").strip()

        email = cell(raw, "email").lower()
        name = cell(raw, "name")
        team_name = cell(raw, "team_name")
        team_size = cell(raw, "team_size")

        error_code = _validate_row(email, name, team_name, seen_emails)
        if error_code is None:
            seen_emails.add(email)
        rows.append(
            ImportRow(
                row_number=row_number,
                email=email,
                name=name,
                team_name=team_name,
                team_size=team_size,
                error_code=error_code,
            )
        )

    return ParseResult(headers=headers, rows=rows)


def _validate_row(email: str, name: str, team_name: str, seen: set[str]) -> str | None:
    if not email:
        return "MISSING_EMAIL"
    if len(email) > MAX_EMAIL_LEN or not _EMAIL_RE.match(email):
        return "INVALID_EMAIL"
    if email in seen:
        return "DUPLICATE_EMAIL_IN_FILE"
    if not name or len(name) < 2:
        return "INVALID_NAME"
    if len(name) > MAX_NAME_LEN:
        return "NAME_TOO_LONG"
    if not team_name or len(team_name) < 2:
        return "INVALID_TEAM_NAME"
    if len(team_name) > MAX_TEAM_NAME_LEN:
        return "TEAM_NAME_TOO_LONG"
    return None
