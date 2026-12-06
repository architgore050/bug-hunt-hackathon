"""Bulk registration import from a Google Forms .xlsx "Responses" export.

Covers the pure converter (real Fall Back layout: one row per team; member
names + registration numbers across a Solo/Duo/Trio/Quadra grid; typically
only the team leader has an email), anomaly surfacing, atomic idempotent
commit, synthetic emails for members without email, capacity, auth (organizer
/admin + step-up, tenant scope), and the operator CLI convert mode.

Synthetic .xlsx files are built in-memory with stdlib zipfile (no openpyxl
dependency in CI).
"""

from __future__ import annotations

import io
import uuid
import zipfile
from xml.sax.saxutils import escape

import pytest
from app.db import app_session
from app.registration_import import (
    SYNTHETIC_EMAIL_DOMAIN,
    convert_registration_xlsx,
    normalize_reg_no,
    parse_registration_xlsx,
    render_team_name,
    synthetic_email_for,
)
from conftest import STAFF_PW, login
from fastapi.testclient import TestClient
from sqlalchemy import text

# Real "Fall Back registration form (Responses)" header row (1-based order).
REAL_HEADERS = [
    "Timestamp",
    "Name",
    "Reg.No.",
    "Email",
    "Team size",
    "Member name",
    "Reg.No. 2",
    "Member 1 Name (Team leader)",
    "Member 1 Reg.No.",
    "Member 2 Name",
    "Member 2 Reg.No.",
    "Member 1 Name (Team leader) 2",
    "Member 1 Reg.No. 2",
    "Member 2 Name 2",
    "Member 2 Reg.No. 2",
    "Member 3 Name",
    "Member 3 Reg.No.",
    "Member 1 Name (Team leader) 3",
    "Member 1 Reg.No. 3",
    "Member 2 Name 2",
    "Member 2 Reg.No. 2",
    "Member 3 Name 2",
    "Member 3 Reg.No. 2",
    "Member 4 Name",
    "Member 4 Reg.No.",
    "Attach the payment screenshot",
    "12-Digit transaction ID",
    "Referral (If Applicable) ",
    "Referral (If Applicable)  2",
    "Referral (If Applicable)  3",
    "Referral (If Applicable)  4",
    "Email Address",
]


def _col_letters(idx: int) -> str:
    out = ""
    n = idx
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out = chr(65 + rem) + out
    return out


def make_xlsx(
    rows: list[dict[int, object]],
    headers: list[str] | None = None,
    *,
    use_shared_strings: bool = False,
    numeric_columns: frozenset[int] = frozenset(),
) -> bytes:
    """Build a minimal valid .xlsx in memory.

    Mirrors the real Google Sheets export mechanics when asked: text cells can
    go through ``xl/sharedStrings.xml`` (``use_shared_strings``) and selected
    columns can be raw numeric cells (``numeric_columns``), like the export's
    Timestamp and transaction-ID cells.
    """
    headers = headers if headers is not None else REAL_HEADERS
    shared: list[str] = []
    shared_index: dict[str, int] = {}

    def _cell(col: int, row_num: int, value: object) -> str:
        ref = f"{_col_letters(col)}{row_num}"
        raw = str(value)
        if col in numeric_columns:
            return f'<c r="{ref}"><v>{escape(raw)}</v></c>'
        if use_shared_strings:
            if raw not in shared_index:
                shared_index[raw] = len(shared)
                shared.append(raw)
            return f'<c r="{ref}" t="s"><v>{shared_index[raw]}</v></c>'
        return f'<c r="{ref}" t="inlineStr"><is><t>{escape(raw)}</t></is></c>'

    # row 1 is header; data rows start at sheet row 2
    sheet_rows_xml = []
    header_cells = "".join(_cell(c, 1, h) for c, h in enumerate(headers, start=1))
    sheet_rows_xml.append(f'<row r="1">{header_cells}</row>')
    for r_off, row in enumerate(rows, start=1):
        sheet_row_num = 1 + r_off
        cells = "".join(_cell(c, sheet_row_num, v) for c, v in sorted(row.items()))
        sheet_rows_xml.append(f'<row r="{sheet_row_num}">{cells}</row>')
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(sheet_rows_xml)}</sheetData></worksheet>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            "</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Responses" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            "</Relationships>",
        )
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
        if use_shared_strings:
            items = "".join(f"<si><t>{escape(s)}</t></si>" for s in shared)
            zf.writestr(
                "xl/sharedStrings.xml",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">{items}</sst>',
            )
    return buf.getvalue()


def solo_row(leader, reg, email=None, *, member_name=None, member_reg=None, size="Solo (1): ₹75/-", email_alt=None):
    row: dict[int, object] = {1: "46358.0", 2: leader, 3: reg, 5: size}
    if email:
        row[4] = email
    if member_name is not None:
        row[6] = member_name
        row[7] = member_reg if member_reg is not None else reg
    if email_alt:
        row[32] = email_alt
    return row


def quadra_row(leader, reg, email, m1, m1r, m2, m2r, m3, m3r, m4, m4r, size="Quadra (4): ₹179/-"):
    return {
        1: "46357.0",
        2: leader,
        3: reg,
        4: email,
        5: size,
        18: m1,
        19: m1r,
        20: m2,
        21: m2r,
        22: m3,
        23: m3r,
        24: m4,
        25: m4r,
    }


# ---------------------------------------------------------------------------
# Pure converter
# ---------------------------------------------------------------------------


def test_normalize_reg_no():
    assert normalize_reg_no(" 25bai10918 ") == "25BAI10918"
    assert normalize_reg_no("24BEC10017 ") == "24BEC10017"
    assert normalize_reg_no("272.0") == "272"
    assert normalize_reg_no(272.0) == "272"
    assert normalize_reg_no(None) == ""
    assert normalize_reg_no("") == ""


def test_synthetic_email_deterministic():
    a = synthetic_email_for("25BAI10568", "Ayush Gautam", 1)
    b = synthetic_email_for("25BAI10568", "Ayush Gautam", 1)
    assert a == b == f"ayush.gautam.25bai10568@{SYNTHETIC_EMAIL_DOMAIN}"
    # whitespace is trimmed/collapsed, case folded, invalid local-part chars become dots
    assert synthetic_email_for("25BAI10568", "  Ayush   Gautam  ", 1) == a
    assert synthetic_email_for("25BAI10568", "Ayush/Gautam", 1) == a
    # a member without a registration number still gets a deterministic address
    no_reg = synthetic_email_for("", "Jane Doe", 3)
    assert no_reg == f"jane.doe.3@{SYNTHETIC_EMAIL_DOMAIN}"
    assert synthetic_email_for("", "Jane Doe", 3) == no_reg
    # the file-wide index keeps same-name members without a reg no distinct
    assert synthetic_email_for("", "Jane Doe", 4) != no_reg
    # the domain stays configurable
    assert synthetic_email_for("25BAI10568", "Ayush Gautam", 1, domain="example.test").endswith("@example.test")
    # a member without a name falls back to the registration number
    assert synthetic_email_for("25BAI10568", "", 2) == f"25bai10568@{SYNTHETIC_EMAIL_DOMAIN}"
    # neither identity present: member index is the last-resort discriminator
    assert synthetic_email_for("", "", 4) == f"member-4@{SYNTHETIC_EMAIL_DOMAIN}"
    # long names are truncated but never drop the unique registration number
    long_local = synthetic_email_for("25BAI10568", "A" * 100, 1).split("@", 1)[0]
    assert len(long_local) <= 64
    assert long_local.endswith(".25bai10568")


def test_render_team_name_unknown_key_falls_back():
    assert render_team_name("Team {bogus}", 1, "X", "Y").startswith("Team 01 - X")


def test_parse_real_layout_all_sections():
    rows = [
        solo_row("Manish Patel", "24BEC10017", "manish@x.edu", member_name="Manish Patel", member_reg="24BEC10017"),
        {  # Duo section
            1: "46358.9",
            2: "Ashutosh Dubey",
            3: "25BAI10596",
            5: "Duo (2): ₹119/-",
            8: "Ashutosh Dubey",
            9: "25BAI10596",
            10: "Other Person",
            11: "25BSA10023",
        },
        {  # Trio section
            1: "46358.9",
            2: "Trio Lead",
            3: "TRI01",
            5: "Trio (3): ₹150/-",
            12: "Trio Lead",
            13: "TRI01",
            14: "Two",
            15: "TRI02",
            16: "Three",
            17: "TRI03",
        },
        quadra_row("Kanika", "26BAI10354", "kanika@x.edu", "Kanika", "26BAI10354", "T", "T2", "M", "M3", "A", "A4"),
        {1: "46360.0", 26: "https://drive.google.com/open?id=x"},  # response data but no member identity
        # no top-level leader: the first section member is the form filler/leader
        {1: "46360.5", 5: "Duo (2): ₹119/-", 8: "Section Leader", 9: "SL1", 10: "Second", 11: "S2"},
        # top-level leader without a registration number, repeated in the section
        {1: "46360.6", 2: "Same Person", 5: "Duo (2): ₹119/-", 8: "Same Person", 9: "25XX10001"},
    ]
    data = make_xlsx(rows)
    teams, blank = parse_registration_xlsx(data, filename="t.xlsx")
    # row 5 has response data but no member identity -> empty-member marker
    assert len(teams) == 7
    assert blank == 0

    solo = teams[0]
    assert len(solo.members) == 1
    assert solo.members[0].name == "Manish Patel"
    assert solo.members[0].is_lead
    assert solo.members[0].email == "manish@x.edu"
    assert solo.declared_team_size == 1

    duo = teams[1]
    names = [m.name for m in duo.members]
    regs = [m.registration_id for m in duo.members]
    assert names == ["Ashutosh Dubey", "Other Person"], names
    assert regs == ["25BAI10596", "25BSA10023"], regs  # same name, different reg => two members
    assert duo.declared_team_size == 2

    trio = teams[2]
    assert [m.name for m in trio.members] == ["Trio Lead", "Two", "Three"]
    assert trio.declared_team_size == 3

    quadra = teams[3]
    assert [m.name for m in quadra.members] == ["Kanika", "T", "M", "A"]
    assert quadra.declared_team_size == 4
    assert quadra.members[0].email == "kanika@x.edu"
    assert all(not m.email for m in quadra.members[1:])  # only leader has email
    assert quadra.payment_screenshot_url == ""

    empty = teams[4]
    assert empty.members == []
    # the form submitter (first member) is the leader on every team shape
    assert solo.members[0].is_lead
    assert duo.members[0].is_lead
    assert trio.members[0].is_lead
    assert quadra.members[0].is_lead

    # no top-level leader: the first section member is the form filler/leader
    no_top = teams[5]
    assert [m.name for m in no_top.members] == ["Section Leader", "Second"]
    assert no_top.members[0].is_lead
    assert not no_top.members[1].is_lead

    # top-level leader without reg no, repeated in the section: one member,
    # with the section's registration number adopted
    merged = teams[6]
    assert len(merged.members) == 1
    assert merged.members[0].name == "Same Person"
    assert merged.members[0].registration_id == "25XX10001"
    assert merged.members[0].is_lead


def test_leader_email_from_either_column():
    rows = [solo_row("L", "R", email=None, member_name="L", member_reg="R", email_alt="leader@x.edu")]
    teams, _ = parse_registration_xlsx(make_xlsx(rows))
    assert teams[0].members[0].email == "leader@x.edu"
    assert teams[0].leader_email == "leader@x.edu"


def test_parse_shared_strings_and_numeric_cells():
    """The real Google Sheets export stores text in sharedStrings and numbers raw."""
    row = {
        1: "46358.9",
        2: "Leader Person",
        3: "25BAI10001",
        4: "leader@x.edu",
        5: "Duo (2): ₹119/-",
        8: "Leader Person",
        9: "25BAI10001",
        10: "Second Person",
        11: "25BAI10002",
    }
    data = make_xlsx([row], use_shared_strings=True, numeric_columns=frozenset({1}))
    teams, _ = parse_registration_xlsx(data)
    team = teams[0]
    assert team.timestamp.startswith("2026-12-02T")  # Excel serial converted, not left raw
    assert [m.name for m in team.members] == ["Leader Person", "Second Person"]
    assert team.members[0].email == "leader@x.edu"
    assert team.declared_team_size == 2


def test_convert_uses_template_and_flags_invalid_email():
    row = solo_row("Leader", "R1", email="not-an-email", member_name="Leader", member_reg="R1")
    report = convert_registration_xlsx(make_xlsx([row]), team_name_template="Squad {n}")
    assert report["teams"][0]["proposed_name"] == "Squad 1"
    codes = {a["code"] for a in report["anomalies"]}
    assert "INVALID_EMAIL" in codes


def test_convert_registration_xlsx_shape_and_anomalies():
    rows = [
        quadra_row("Kanika", "26BAI10354", "k@x.edu", "Kanika", "26BAI10354", "T", "T2", "M", "M3", "A", "A4"),
        solo_row("Solo Person", "S001", email=None),
    ]
    report = convert_registration_xlsx(make_xlsx(rows), filename="f.xlsx")
    assert report["teams_total"] == 2
    assert report["participants_total"] == 5
    assert report["file_sha256"]
    codes = {a["code"] for a in report["anomalies"]}
    assert "MISSING_EMAIL" in codes  # solo leader without email
    # non-leader members without email also flagged
    assert any(a.get("member_name") == "T" for a in report["anomalies"] if a["code"] == "MISSING_EMAIL")
    # team membership is surfaced per team, in sheet order, leader first
    quadra, solo = report["teams"]
    assert quadra["proposed_name"].startswith("Team 01 - Kanika")
    assert quadra["leader_name"] == "Kanika"
    assert quadra["member_count"] == 4
    assert [m["name"] for m in quadra["members_in_order"]] == ["Kanika", "T", "M", "A"]
    assert quadra["members_in_order"][0]["is_lead"] is True
    assert not any(m["is_lead"] for m in quadra["members_in_order"][1:])
    assert solo["leader_name"] == "Solo Person"
    assert [m["name"] for m in solo["members_in_order"]] == ["Solo Person"]


def test_invalid_xlsx_rejected():
    from app.errors import ApiError

    with pytest.raises(ApiError):
        parse_registration_xlsx(b"not a zip")
    with pytest.raises(ApiError):
        parse_registration_xlsx(b"")


def test_oversized_zip_member_rejected(monkeypatch):
    """A small compressed archive must not be allowed to expand without bound."""
    from app import registration_import as ri
    from app.errors import ApiError

    monkeypatch.setattr(ri, "MAX_XLSX_UNCOMPRESSED_BYTES", 200)
    data = make_xlsx([solo_row("Leader", "R1", "l@x.edu", member_name="Leader", member_reg="R1")])
    with pytest.raises(ApiError):
        ri.parse_registration_xlsx(data)


# ---------------------------------------------------------------------------
# Staff API: preview + commit + idempotency + anomalies + auth
# ---------------------------------------------------------------------------


def _staff(client: TestClient, email: str = "organizer@example.com", *, step_up: bool = True) -> TestClient:
    token = login(client, email)["access_token"]
    staff = TestClient(client.app)
    staff.headers.update({"Authorization": f"Bearer {token}"})
    if step_up:
        r = staff.post("/v1/auth/step-up", json={"password": STAFF_PW})
        assert r.status_code == 200, r.text
    return staff


def _event_id() -> str:
    with app_session() as s:
        return s.execute(text("SELECT id FROM app.events WHERE slug = 'fall-back-2026'")).scalar_one()


def _sample_file() -> bytes:
    rows = [
        quadra_row(
            "Anushka Kumari", "26BCE10265", "anushka@x.edu", "Anushka", "26BCE10265", "K", "K1", "Y", "Y2", "S", "S3"
        ),
        solo_row("Manish Patel", "24BEC10017", "manish@x.edu", member_name="Manish Patel", member_reg="24BEC10017"),
    ]
    return make_xlsx(rows)


def _post(staff: TestClient, event_id: str, kind: str, data: bytes, *, name="reg.xlsx", fields=None):
    return staff.post(
        f"/v1/admin/events/{event_id}/registration-import/{kind}",
        files={"file": (name, data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data=fields or {},
    )


def test_preview_requires_step_up(staff_client):
    event_id = _event_id()
    data = _sample_file()
    staff = _staff(staff_client, step_up=False)
    r = _post(staff, event_id, "preview", data)
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] == "ADMIN_STEP_UP_REQUIRED"


def test_preview_requires_organizer(staff_client):
    event_id = _event_id()
    data = _sample_file()
    # reviewer is staff but NOT organizer/admin; step-up itself succeeds,
    # the route still refuses (step_up_verified requires organizer/admin).
    staff = _staff(staff_client, "reviewer1@example.com", step_up=True)
    r = staff.post(
        f"/v1/admin/events/{event_id}/registration-import/preview",
        files={"file": ("x.xlsx", data)},
    )
    assert r.status_code == 403, r.text


def test_preview_and_commit_idempotent(staff_client, staff_identity_app_session):
    event_id = _event_id()
    data = _sample_file()
    staff = _staff(staff_client, step_up=True)

    with app_session() as s:
        teams_before = s.execute(
            text("SELECT count(*) FROM app.teams WHERE event_id=CAST(:e AS uuid)"), {"e": event_id}
        ).scalar_one()

    # --- preview writes nothing ---
    r = _post(staff, event_id, "preview", data)
    assert r.status_code == 200, r.text
    prev = r.json()
    assert prev["can_commit"] is True
    assert prev["summary"]["teams_to_create"] == 2
    assert prev["summary"]["participants_to_create"] == 5
    assert prev["summary"]["participants_missing_email"] >= 3  # non-leader members
    sha = prev["file_sha256"]
    with app_session() as s:
        assert (
            s.execute(
                text("SELECT count(*) FROM app.teams WHERE event_id=CAST(:e AS uuid)"), {"e": event_id}
            ).scalar_one()
            == teams_before
        )

    # --- commit ---
    r = _post(staff, event_id, "commit", data, fields={"expected_sha256": sha})
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["ok"] is True
    assert len(res["teams_created"]) == 2
    assert len(res["participants_created"]) == 5
    with app_session() as s:
        assert (
            s.execute(
                text("SELECT count(*) FROM app.teams WHERE event_id=CAST(:e AS uuid)"), {"e": event_id}
            ).scalar_one()
            == teams_before + 2
        )
        # Imported template names are provisional until the leader confirms them.
        assert (
            s.execute(
                text(
                    "SELECT bool_and(name_provisional) FROM app.teams "
                    "WHERE event_id=CAST(:e AS uuid) AND name LIKE 'Team 0%'"
                ),
                {"e": event_id},
            ).scalar_one()
            is True
        )
        n = s.execute(
            text(
                "SELECT count(DISTINCT tm.user_id) FROM app.team_members tm JOIN app.teams t ON t.id=tm.team_id WHERE t.event_id=CAST(:e AS uuid) AND tm.team_id IN (SELECT id FROM app.teams WHERE name LIKE 'Team 0%')"
            ),
            {"e": event_id},
        ).scalar_one()
        assert n >= 5
        # audit entry written in same transaction
        assert (
            s.execute(
                text(
                    "SELECT count(*) FROM audit.entries WHERE action='registration.imported' AND entity_id=CAST(:e AS text)"
                ),
                {"e": event_id},
            ).scalar_one()
            >= 1
        )

    # synthetic emails for members without email
    with app_session() as s:
        synth = s.execute(
            text("SELECT count(*) FROM app.users WHERE email LIKE :p"), {"p": f"%@{SYNTHETIC_EMAIL_DOMAIN}"}
        ).scalar_one()
        assert synth >= 3
        # passwordless participant accounts
        assert (
            s.execute(
                text(
                    "SELECT count(*) FROM app.users WHERE role='participant' AND password_hash IS NULL AND email LIKE :p"
                ),
                {"p": f"%@{SYNTHETIC_EMAIL_DOMAIN}"},
            ).scalar_one()
            >= 3
        )

    # --- re-run: idempotent, no duplicates ---
    r = _post(staff, event_id, "commit", data)
    assert r.status_code == 200, r.text
    res2 = r.json()
    assert res2["teams_created"] == []
    assert len(res2["teams_reused"]) == 2
    assert res2["participants_created"] == []
    with app_session() as s:
        assert (
            s.execute(
                text("SELECT count(*) FROM app.teams WHERE event_id=CAST(:e AS uuid)"), {"e": event_id}
            ).scalar_one()
            == teams_before + 2
        )


def test_commit_rejects_when_preview_has_errors(staff_client, staff_identity_app_session):
    event_id = _event_id()
    staff = _staff(staff_client, step_up=True)
    rows = [
        quadra_row("A", "RA", "a@x.edu", "A", "RA", "B", "RB", "C", "RC", "D", "RD", size="Quadra (4): ₹179/-"),
        quadra_row("E", "RE", "e@x.edu", "E", "RE", "F", "RF", "G", "RG", "H", "RH"),
    ]
    # duplicate registration number across two teams -> DUPLICATE_REG_NO error
    rows[1] = quadra_row("E", "RE", "e@x.edu", "E", "RE", "A", "RA", "G", "RG", "H", "RH")
    data = make_xlsx(rows)
    r = _post(staff, event_id, "commit", data)
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"
    assert r.json()["error"]["details"]["error_count"] >= 1


def test_expected_sha256_mismatch(staff_client):
    event_id = _event_id()
    staff = _staff(staff_client, step_up=True)
    r = _post(staff, event_id, "commit", _sample_file(), fields={"expected_sha256": "0" * 64})
    assert r.status_code == 422, r.text


def test_unknown_event_404(staff_client):
    staff = _staff(staff_client, step_up=True)
    import uuid

    r = _post(staff, str(uuid.uuid4()), "preview", _sample_file())
    assert r.status_code == 404, r.text


def test_anomaly_team_size_mismatch_not_error(staff_client):
    event_id = _event_id()
    staff = _staff(staff_client, step_up=True)
    # declared Quadra(4) but only one member -> anomaly, still can_commit
    row = solo_row(
        "Solo Person", "S001", "s@x.edu", member_name="Solo Person", member_reg="S001", size="Quadra (4): ₹179/-"
    )
    r = _post(staff, event_id, "preview", make_xlsx([row]))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["can_commit"] is True
    assert any(a["code"] == "TEAM_SIZE_MISMATCH" for a in body["anomalies"])


def test_require_all_members_have_email_strict(staff_client):
    event_id = _event_id()
    staff = _staff(staff_client, step_up=True)
    row = quadra_row("K", "KR", "k@x.edu", "K", "KR", "T", "T2", "M", "M3", "A", "A4")
    r = _post(staff, event_id, "preview", make_xlsx([row]), fields={"require_all_members_have_email": "true"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["can_commit"] is False
    assert any(e["code"] == "MISSING_EMAIL_STRICT" for e in body["errors"])


def test_strict_mode_blocks_invalid_email(staff_client):
    event_id = _event_id()
    staff = _staff(staff_client, step_up=True)
    row = solo_row("Leader", "R1", email="not-an-email", member_name="Leader", member_reg="R1")
    r = _post(staff, event_id, "preview", make_xlsx([row]), fields={"require_all_members_have_email": "true"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["can_commit"] is False
    assert any(e["code"] == "MISSING_EMAIL_STRICT" for e in body["errors"])


def test_duplicate_rendered_team_name_blocks(staff_client):
    event_id = _event_id()
    staff = _staff(staff_client, step_up=True)
    rows = [
        solo_row("First Leader", "R1", "a@x.edu", member_name="First Leader", member_reg="R1"),
        solo_row("Second Leader", "R2", "b@x.edu", member_name="Second Leader", member_reg="R2"),
    ]
    r = _post(staff, event_id, "preview", make_xlsx(rows), fields={"team_name_template": "Team X"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["can_commit"] is False
    assert any(e["code"] == "TEAM_NAME_COLLISION" for e in body["errors"])
    # the colliding row is not counted as another team to create
    assert body["summary"]["teams_to_create"] == 1


def test_participant_cap_counts_existing_tenant_users(staff_client, staff_identity_app_session):
    """An existing tenant account joining the event counts toward max_participants."""
    event_id = _event_id()
    existing_email = "existing.person@x.edu"
    with app_session() as s:
        tenant_id = s.execute(
            text("SELECT tenant_id FROM app.events WHERE id = CAST(:e AS uuid)"), {"e": event_id}
        ).scalar_one()
        current = s.execute(
            text(
                "SELECT count(DISTINCT tm.user_id) FROM app.team_members tm "
                "JOIN app.teams t ON t.id = tm.team_id WHERE t.event_id = CAST(:e AS uuid)"
            ),
            {"e": event_id},
        ).scalar_one()
        s.execute(
            text(
                "INSERT INTO app.users (id, tenant_id, email, name, role, password_hash) "
                "VALUES (CAST(:i AS uuid), CAST(:t AS uuid), :e, 'Existing Person', 'participant', NULL)"
            ),
            {"i": str(uuid.uuid4()), "t": tenant_id, "e": existing_email},
        )
        s.execute(
            text("UPDATE app.events SET max_participants = :m WHERE id = CAST(:e AS uuid)"),
            {"m": int(current) + 1, "e": event_id},
        )

    staff = _staff(staff_client, step_up=True)
    duo = {
        1: "46358.0",
        2: "Existing Person",
        3: "R1",
        4: existing_email,
        5: "Duo (2): ₹119/-",
        8: "Existing Person",
        9: "R1",
        10: "New Person",
        11: "R2",
    }
    r = _post(staff, event_id, "preview", make_xlsx([duo]))
    assert r.status_code == 200, r.text
    body = r.json()
    assert any(e["code"] == "PARTICIPANT_CAP_EXCEEDED" for e in body["errors"]), body["summary"]


def test_closed_event_refused(staff_client, staff_identity_app_session):
    event_id = _event_id()
    with app_session() as s:
        s.execute(text("UPDATE app.events SET status = 'closed' WHERE id = CAST(:e AS uuid)"), {"e": event_id})
    staff = _staff(staff_client, step_up=True)
    r = _post(staff, event_id, "preview", _sample_file())
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_invalid_team_name_template(staff_client):
    event_id = _event_id()
    staff = _staff(staff_client, step_up=True)
    r = _post(staff, event_id, "preview", _sample_file(), fields={"team_name_template": "Team {bogus}"})
    assert r.status_code == 422, r.text
    # an unbounded padding spec would allocate a huge string server-side
    r = _post(staff, event_id, "preview", _sample_file(), fields={"team_name_template": "Team {n:999999999}"})
    assert r.status_code == 422, r.text


def test_team_cap_enforced(staff_client, staff_identity_app_session):
    event_id = _event_id()
    with app_session() as s:
        current = s.execute(
            text("SELECT count(*) FROM app.teams WHERE event_id = CAST(:e AS uuid)"), {"e": event_id}
        ).scalar_one()
        s.execute(
            text("UPDATE app.events SET max_teams = :m WHERE id = CAST(:e AS uuid)"),
            {"m": int(current), "e": event_id},
        )
    staff = _staff(staff_client, step_up=True)
    r = _post(staff, event_id, "preview", _sample_file())
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["can_commit"] is False
    assert any(e["code"] == "TEAM_CAP_EXCEEDED" for e in body["errors"])


def test_non_participant_account_email_blocks(staff_client):
    event_id = _event_id()
    staff = _staff(staff_client, step_up=True)
    row = solo_row("Organizer", "R1", "organizer@example.com", member_name="Organizer", member_reg="R1")
    r = _post(staff, event_id, "preview", make_xlsx([row]))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["can_commit"] is False
    assert any(e["code"] == "NON_PARTICIPANT_ACCOUNT" for e in body["errors"])


def test_participant_already_in_another_team_blocks(staff_client):
    event_id = _event_id()
    with app_session() as s:
        email = s.execute(
            text(
                "SELECT u.email FROM app.users u JOIN app.team_members tm ON tm.user_id = u.id "
                "JOIN app.teams t ON t.id = tm.team_id WHERE t.event_id = CAST(:e AS uuid) LIMIT 1"
            ),
            {"e": event_id},
        ).scalar_one()
    staff = _staff(staff_client, step_up=True)
    row = solo_row("Seeded Participant", "R999", email, member_name="Seeded Participant", member_reg="R999")
    r = _post(staff, event_id, "preview", make_xlsx([row]))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["can_commit"] is False
    assert any(e["code"] == "PARTICIPANT_IN_OTHER_TEAM" for e in body["errors"])


def test_cli_convert_mode(capsys, tmp_path):
    data = _sample_file()
    p = tmp_path / "reg.xlsx"
    p.write_bytes(data)
    # invoke the CLI module directly
    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location(
        "import_registrations", _repo_root() / "scripts" / "import_registrations.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    old_argv = sys.argv
    sys.argv = ["import_registrations.py", "convert", str(p)]
    try:
        assert mod.main() == 0
    finally:
        sys.argv = old_argv
    out = capsys.readouterr().out
    import json

    report = json.loads(out)
    assert report["teams_total"] == 2
    assert report["participants_total"] == 5


def _repo_root():
    from pathlib import Path

    return Path(__file__).resolve().parent.parent.parent
