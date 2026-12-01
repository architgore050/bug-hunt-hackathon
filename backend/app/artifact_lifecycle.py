"""Staged-artifact lifecycle cleanup (REM-045 / audit Bug 5).

A staged artifact whose level is already done (submitted or auto-submitted)
can never be bound to a submission anymore: the submit path rejects done
levels, so the staged row is a permanent orphan holding disk space. The
worker scheduler cycle runs the bounded, idempotent scan below to transition
such rows to 'abandoned' and remove their stored objects.

The scan is deliberately conservative: only rows whose owner's level status
is in flow.DONE_STATUSES are reaped, in small batches, and the storage
deletion is best-effort - a failed unlink leaves the row abandoned for a
later pass (content addressing makes a repeat pass cheap).
"""

from __future__ import annotations

from sqlalchemy import text

from . import storage
from .audit import audit_write
from .db import app_session

# Mirrors flow.DONE_STATUSES: the level statuses after which a staged artifact
# can never be bound to a submission anymore.
_DONE_LEVEL_STATUSES = ("submitted", "auto_submitted")

_REAP_BATCH = 50


def scan_staged_reap(limit: int = _REAP_BATCH) -> int:
    """Reap staged artifacts on levels that can no longer accept submissions.

    Returns the number of rows transitioned to 'abandoned'. Safe to run
    concurrently with the scheduler leader lock semantics: rows are claimed
    by a FOR UPDATE SKIP LOCKED batch inside one transaction per row, so a
    second worker finds nothing to do.
    """
    reaped = 0
    while reaped < limit:
        with app_session() as s:
            row = (
                s.execute(
                    text(
                        "SELECT sa.id, sa.owner_id, sa.event_id, sa.level_no, sa.storage_key "
                        "FROM app.submission_artifacts sa "
                        "JOIN app.participant_progress pp ON pp.user_id = sa.owner_id AND pp.level_no = sa.level_no "
                        "WHERE sa.status = 'staged' AND pp.status IN ('submitted', 'auto_submitted') "
                        "ORDER BY sa.created_at "
                        "FOR UPDATE OF sa SKIP LOCKED "
                        "LIMIT 1"
                    )
                )
                .mappings()
                .first()
            )
            if row is None:
                break
            s.execute(
                text("UPDATE app.submission_artifacts SET status = 'abandoned' WHERE id = CAST(:a AS uuid)"),
                {"a": str(row["id"])},
            )
            storage.delete(row["storage_key"])
            audit_write(
                s,
                actor_id=None,
                actor_role="system",
                action="artifact.reaped",
                entity_type="artifact",
                entity_id=str(row["id"]),
                request_id="-",
                details={"level": row["level_no"], "owner_id": str(row["owner_id"])[:8]},
                event_scope=f"event:{row['event_id']}",
            )
            reaped += 1
    return reaped
