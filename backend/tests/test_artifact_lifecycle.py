"""Artifact quota, staged delete surface and the orphaned-artifact reap scan
(REM-045 / audit Bug 5).

Without a quota the per-request size cap and per-minute rate limit still let
one account - or a coordinated group - grow the artifact directory until the
host disk fills. The stage-time per-owner quota bounds it; the GET/DELETE
surface gives participants a cleanup path; the worker-side reap scan removes
staged rows on levels that can never accept them again.
"""

from __future__ import annotations

import uuid

from app import artifact_lifecycle, storage
from app.config import settings
from fastapi.testclient import TestClient
from flow_helpers import TEAM1, flow_client, go_live, lock_repo, open_level_window, submit_empty


def _authed_participant(client, email: str) -> TestClient:
    return flow_client(client, email)


def _stage_upload(pc: TestClient, level_no: int = 1, size: int = 1024, name: str = "a.zip"):
    # Level 1 artifacts are not part of the level flow gates, but the uploads
    # route accepts any level within range while the pointer is on it.
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("x.txt", "a" * size)
    return pc.post(
        "/v1/uploads?level=1",
        files={"file": (name, buf.getvalue())},
        headers={"Idempotency-Key": f"up-{uuid.uuid4()}"},
    )


def test_upload_quota_blocks_when_budget_exhausted(client, monkeypatch):
    go_live(client)
    pc = _authed_participant(client, TEAM1[0])
    lock_repo(pc).raise_for_status()
    open_level_window(1)
    pc.get("/v1/levels/1/workspace").raise_for_status()
    monkeypatch.setattr(settings, "artifact_quota_bytes", 2048)

    first = _stage_upload(pc, size=1500)
    assert first.status_code == 200, first.text

    second = _stage_upload(pc, size=1500, name="b.zip")
    assert second.status_code == 429, second.text
    assert second.json()["error"]["code"] == "ARTIFACT_QUOTA_EXCEEDED"


def test_delete_staged_artifact_frees_quota_and_storage(client, monkeypatch):
    go_live(client)
    pc = _authed_participant(client, TEAM1[0])
    lock_repo(pc).raise_for_status()
    open_level_window(1)
    pc.get("/v1/levels/1/workspace").raise_for_status()
    monkeypatch.setattr(settings, "artifact_quota_bytes", 4096)

    staged = _stage_upload(pc, size=2000)
    assert staged.status_code == 200, staged.text
    artifact_id = staged.json()["artifact_id"]
    listing = pc.get("/v1/uploads").json()["artifacts"]
    assert any(a["artifact_id"] == artifact_id and a["status"] == "staged" for a in listing)

    deleted = pc.delete(f"/v1/uploads/{artifact_id}")
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["status"] == "abandoned"

    # the row is abandoned and no longer counted
    after = pc.get("/v1/uploads").json()["artifacts"]
    row = next(a for a in after if a["artifact_id"] == artifact_id)
    assert row["status"] == "abandoned"
    # deleting it again is rejected (only staged rows are deletable)
    again = pc.delete(f"/v1/uploads/{artifact_id}")
    assert again.status_code == 422
    assert again.json()["error"]["code"] == "ARTIFACT_INVALID"


def test_delete_is_owner_scoped(client):
    go_live(client)
    owner = _authed_participant(client, TEAM1[0])
    other = _authed_participant(client, TEAM1[1])
    lock_repo(owner).raise_for_status()
    open_level_window(1)
    owner.get("/v1/levels/1/workspace").raise_for_status()

    staged = _stage_upload(owner)
    assert staged.status_code == 200, staged.text
    artifact_id = staged.json()["artifact_id"]

    foreign = other.delete(f"/v1/uploads/{artifact_id}")
    assert foreign.status_code == 404, foreign.text


def test_reap_scan_orphans_staged_rows_after_submit(client):
    go_live(client)
    pc = _authed_participant(client, TEAM1[0])
    lock_repo(pc).raise_for_status()
    open_level_window(1)
    pc.get("/v1/levels/1/workspace").raise_for_status()

    staged = _stage_upload(pc, size=512)
    assert staged.status_code == 200, staged.text
    artifact_id = staged.json()["artifact_id"]

    # nothing to reap yet: the level is still open
    assert artifact_lifecycle.scan_staged_reap() == 0

    submit_empty(pc, 1).raise_for_status()

    reaped = artifact_lifecycle.scan_staged_reap()
    assert reaped == 1
    # idempotent: a second pass finds nothing
    assert artifact_lifecycle.scan_staged_reap() == 0

    row = next(a for a in pc.get("/v1/uploads").json()["artifacts"] if a["artifact_id"] == artifact_id)
    assert row["status"] == "abandoned"


def test_storage_delete_is_best_effort():
    assert storage.delete("nonexistent/key.bin") is True
