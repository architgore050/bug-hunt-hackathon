#!/usr/bin/env python3
"""Evaluator worker entry point (REM-002 Wave 3 — a REAL process now).

The durable job loop (``worker.run_loop``) is unchanged; what changed with
Wave 3 is the IDENTITY this process boots with, built from its own settings
(``app.config_evaluator.EvaluatorSettings``):

- ``DATABASE_URL_APP`` must point at the ``evaluator_app`` role (SELECT on
  every app table + INSERT/UPDATE on the traced worker write set only — see
  docs/implementation/REM-002/DB_ROLE_MATRIX.md). The app engine is rebound
  explicitly via ``app.db.init_app_engine`` so the process never runs on the
  import-time ``app_api`` default.
- ``DATABASE_URL_GT`` must point at the ``gt_reader`` role (SELECT on
  gt_bugs/gt_aliases/gt_locations/gt_flags ONLY — the evaluator can read the
  answer key but never write or alter it).

Both DSNs are validated for production (dev-only credential sentinels) and
the process fails fast when either is missing: an evaluator without GT access
or without its own app identity must not boot at all, and the failure names
the variable (never its value). The legacy combined entrypoint
(``python worker.py``) keeps working unchanged until Wave 4 retires it.

Run with:  python evaluator_worker.py   (Wave 4 wires compose/systemd here)
"""

from __future__ import annotations

import logging

from app import db
from app.config import validate_app_dsn_for_production, validate_gt_dsn_for_production
from app.config_evaluator import get_evaluator_settings
from app.db_gt import get_gt_engine, init_gt_engine

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s evaluator-worker %(message)s")
log = logging.getLogger("evaluator-worker")

PROCESS_NAME = "bughunt-evaluator"


def main() -> None:
    """Boot the evaluator worker on its own least-privilege identities."""
    settings = get_evaluator_settings()
    # Fail fast with the variable NAME in the message (never the value):
    # without its own app identity the process would silently run as the
    # import-time app_api default, which is exactly the over-privilege this
    # split removes (spec section 4.6).
    app_url = settings.database_url_app
    if not app_url:
        raise SystemExit(
            "DATABASE_URL_APP is not configured: the evaluator worker must boot with its own "
            "evaluator_app identity (REM-002 Wave 3: no ambient app_api fallback; bind the app "
            "engine explicitly via DATABASE_URL_APP)"
        )
    # Same fail-fast contract as the GT side (worker.py since Wave 1): without
    # a GT URL there is no way to evaluate anything.
    gt_url = settings.database_url_gt
    if not gt_url:
        raise SystemExit(
            "DATABASE_URL_GT is not configured: the evaluator worker cannot read ground truth "
            "(REM-002: the gt engine is initialized explicitly per process; there is no ambient default)"
        )
    gt_violations = validate_gt_dsn_for_production(gt_url, process_name=PROCESS_NAME)
    if gt_violations:
        raise SystemExit(
            "Refusing to start the evaluator worker with an insecure GT configuration: " + "; ".join(gt_violations)
        )
    # W23-R1-a MAJOR M1: identity PINNING. A wrong-but-present DSN (e.g. the
    # broad app_api or gt_admin credentials) must not boot silently — the
    # evaluator process is only ever evaluator_app + gt_reader (spec section
    # 4.6: least privilege, derived from the actual SQL, proven by the grant
    # tests). Names only, never values, in the error.
    app_violations = validate_app_dsn_for_production(app_url, process_name=PROCESS_NAME)
    if app_violations:
        raise SystemExit(
            "Refusing to start the evaluator worker with an insecure app configuration: " + "; ".join(app_violations)
        )
    from app.config import _dsn_role, dsn_has_identity_override

    if dsn_has_identity_override(app_url) or dsn_has_identity_override(gt_url):
        raise SystemExit(
            "Evaluator identity pinning failed: a user=/username= query parameter would override "
            "the connect role (W23-R2-a M1); configure the DSN role in the userinfo, not the query"
        )
    _expected = {"app": "evaluator_app", "gt": "gt_reader"}
    _actual = {"app": _dsn_role(app_url), "gt": _dsn_role(gt_url)}
    _wrong = [side for side, role in _expected.items() if _actual[side] != role]
    if _wrong:
        raise SystemExit(
            "Evaluator identity pinning failed: "
            + "; ".join(
                f"{side} DSN must use the {role} role (got {_actual[side] or 'an unparseable DSN'})"
                for side, role in _expected.items()
                if side in _wrong
            )
        )
    # Both engines are initialized BEFORE the loop so a bad credential fails
    # at boot, not per job. init_app_engine rebinds the module-global app
    # engine/sessionmaker (idempotent, first init wins); run_loop reads it at
    # call time, so the leader advisory lock also connects as evaluator_app.
    db.init_app_engine(app_url, PROCESS_NAME)
    init_gt_engine(gt_url, PROCESS_NAME)
    log.info(
        "evaluator worker booting on split identities (app role: %s, gt role: %s)",
        db.app_engine.url.username,
        get_gt_engine().url.username,
    )
    # Imported late: worker.run_loop registers every job handler module and
    # runs the durable loop with the exact same semantics as worker.main().
    import worker

    worker.run_loop()


if __name__ == "__main__":
    main()
