"""Staff/admin one-time bulk registration import (Google Forms .xlsx).

Organizer/admin-only, step-up-gated, tenant-scoped. Two endpoints:

- ``POST /v1/admin/events/{event_id}/registration-import/preview`` — parse and
  validate the uploaded .xlsx and return a full preview (proposed teams,
  members, per-member status, anomalies, capacity) WITHOUT writing anything.
- ``POST /v1/admin/events/{event_id}/registration-import/commit`` — re-validate
  inside one transaction (event row locked) and atomically create event teams,
  passwordless participant accounts and memberships. Safe/idempotent re-run.

Multipart form: ``file`` (.xlsx, <= 4 MiB); optional ``expected_sha256`` on
commit (from a prior preview); optional ``create_teams`` (default true),
``team_name_template`` (default ``Team {n:02d} - {leader}``),
``require_all_members_have_email`` (default false).

Never touches the ``gt`` schema; mounted on the staff app only.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile

from ..deps import Principal, step_up_verified
from ..errors import ApiError
from ..registration_import import (
    DEFAULT_TEAM_NAME_TEMPLATE,
    MAX_XLSX_BYTES,
    RegistrationImportOptions,
    build_registration_import_preview,
    commit_registration_import,
)

router = APIRouter(tags=["admin"])


@router.post("/admin/events/{event_id}/registration-import/preview")
async def registration_import_preview(
    event_id: str,
    request: Request,
    file: UploadFile = File(...),
    create_teams: bool = Form(True),
    team_name_template: str = Form(DEFAULT_TEAM_NAME_TEMPLATE),
    require_all_members_have_email: bool = Form(False),
    p: Principal = Depends(step_up_verified),
):
    from ..db import app_session

    data = await file.read()
    _reject_oversized(data)
    filename = file.filename or "registrations.xlsx"
    opts = RegistrationImportOptions(
        create_teams=create_teams,
        team_name_template=team_name_template or DEFAULT_TEAM_NAME_TEMPLATE,
        require_all_members_have_email=require_all_members_have_email,
    )
    with app_session() as s:
        preview = build_registration_import_preview(
            s,
            event_id=event_id,
            tenant_id=p.tenant_id or "",
            data=data,
            filename=filename,
            options=opts,
        )
    return preview.to_dict()


@router.post("/admin/events/{event_id}/registration-import/commit")
async def registration_import_commit(
    event_id: str,
    request: Request,
    file: UploadFile = File(...),
    expected_sha256: str | None = Form(None),
    create_teams: bool = Form(True),
    team_name_template: str = Form(DEFAULT_TEAM_NAME_TEMPLATE),
    require_all_members_have_email: bool = Form(False),
    p: Principal = Depends(step_up_verified),
):
    from ..db import app_session

    data = await file.read()
    _reject_oversized(data)
    filename = file.filename or "registrations.xlsx"
    opts = RegistrationImportOptions(
        create_teams=create_teams,
        team_name_template=team_name_template or DEFAULT_TEAM_NAME_TEMPLATE,
        require_all_members_have_email=require_all_members_have_email,
    )
    with app_session() as s:
        result = commit_registration_import(
            s,
            event_id=event_id,
            tenant_id=p.tenant_id or "",
            actor_id=p.id,
            actor_role=p.role,
            request_id=request.state.request_id,
            data=data,
            filename=filename,
            options=opts,
            expected_sha256=expected_sha256,
        )
    return result


def _reject_oversized(data: bytes) -> None:
    if len(data) > MAX_XLSX_BYTES:
        raise ApiError(
            "VALIDATION_ERROR",
            details={"file": f"File exceeds the {MAX_XLSX_BYTES // (1024 * 1024)} MiB limit."},
        )
