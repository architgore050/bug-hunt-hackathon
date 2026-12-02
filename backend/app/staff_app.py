"""Staff/admin API application factory (REM-002 Wave 1).

Separately supervised service (spec §5.2): organizer/admin configuration,
review, malpractice incidents, organizer workspace/execution control and —
until Wave 2 moves them to ``admin_gt.py`` — the GT-authoring routes that
today live in ``routers/admin.py``. It is never mounted inside the
participant app and is placed behind the admin-origin gateway.

GT wiring: the lifespan calls ``init_gt_engine`` ONLY when a GT URL is
configured (``StaffSettings.database_url_gt`` — env ``DATABASE_URL_GT`` for
operators, constructor injection for tests). When no URL is configured the
app still constructs — route/dependency tests can run without GT — but
gt-dependent routes raise ``RuntimeError("gt engine not initialized for
this process")`` at call time. That is the documented guard; it fails
closed, never silently degrades.

``auth`` and ``leaderboard`` are mounted here as well as on the participant
app (same handlers, same server-side auth) so staff log in and refresh on
their own origin with no cross-origin cookies (WAVE_PLAN §4.2).
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI

from .config import settings, validate_gt_dsn_for_production, validate_production_config
from .config_staff import StaffSettings, get_staff_settings
from .db_gt import init_gt_engine
from .deps import validate_uuid_path_params
from .http_stack import (
    add_health_endpoint,
    add_ops_flags_endpoint,
    add_readyz_endpoint,
    add_root_endpoint,
    configure_http_stack,
)
from .routers import (
    admin,
    admin_levels,
    admin_malpractice,
    auth,
    execution_admin,
    leaderboard,
    review,
    workspace_admin,
)

log = logging.getLogger("bughunt")

# Frozen mount list (WAVE_PLAN §3.4). Agent B adds routers only here; the
# participant mount list is untouchable without lead review.
STAFF_ROUTERS = (
    auth,
    leaderboard,
    review,
    admin,
    admin_levels,
    admin_malpractice,
    workspace_admin,
    execution_admin,
)


def init_staff_gt_engine(
    database_url_gt: str | None = None,
    *,
    application_name: str = "bughunt-staff-api",
) -> bool:
    """Initialize this process's GT engine from explicit settings/env.

    Returns True when a gt engine exists for this process afterwards. Shared
    by this app's lifespan and the transitional combined shim (``app.main``)
    so the shim can wire the env-provided GT URL without importing
    ``app.db_gt`` itself (the import allowlist in test_process_isolation.py
    keeps db_gt imports inside this module).
    """
    url = database_url_gt if database_url_gt is not None else get_staff_settings().database_url_gt
    if not url:
        return False
    init_gt_engine(url, application_name)
    return True


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Default (env-configured) staff lifespan — what ``app.staff_app:app`` runs.

    Same behavior as the factory's internal lifespan with the module-default
    settings: production guards, then explicit (idempotent) GT engine init.
    """
    violations = validate_production_config()
    if violations:
        for v in violations:
            log.critical("startup config violation: %s", v)
        raise RuntimeError("Refusing to start in production with insecure configuration: " + "; ".join(violations))
    # REM-002: the gt engine is initialized EXPLICITLY by this process's
    # entrypoint (idempotent). Without a configured GT URL the app still
    # serves its non-GT routes; gt-dependent routes raise at call time.
    gt_violations = validate_gt_dsn_for_production(get_staff_settings().database_url_gt, process_name="staff-api")
    if gt_violations:
        for v in gt_violations:
            log.critical("startup config violation: %s", v)
        raise RuntimeError("Refusing to start the staff API with an insecure GT configuration: " + "; ".join(gt_violations))
    if init_staff_gt_engine(application_name="bughunt-staff-api"):
        log.info("gt engine initialized for the staff API (application_name=bughunt-staff-api)")
    else:
        log.warning("no GT URL configured for the staff API; GT-authoring routes will fail at call time until one is")
    log.info(
        "starting Bug Hunt CTF staff API profile=%s environment=%s",
        settings.profile,
        settings.environment,
    )
    yield
    log.info("staff API shutdown complete")


def create_staff_app(staff_settings: StaffSettings | None = None) -> FastAPI:
    """Build the staff app. ``staff_settings`` (constructor-injected GT URL)
    wins over the module default; tests use it to pass an explicit DSN
    without ever touching the environment."""

    @asynccontextmanager
    async def staff_lifespan(app: FastAPI):
        violations = validate_production_config()
        if violations:
            for v in violations:
                log.critical("startup config violation: %s", v)
            raise RuntimeError("Refusing to start in production with insecure configuration: " + "; ".join(violations))
        effective_gt_url = staff_settings.database_url_gt if staff_settings is not None else None
        gt_violations = validate_gt_dsn_for_production(
            effective_gt_url if effective_gt_url is not None else get_staff_settings().database_url_gt,
            process_name="staff-api",
        )
        if gt_violations:
            for v in gt_violations:
                log.critical("startup config violation: %s", v)
            raise RuntimeError("Refusing to start the staff API with an insecure GT configuration: " + "; ".join(gt_violations))
        if init_staff_gt_engine(
            effective_gt_url,
            application_name="bughunt-staff-api",
        ):
            log.info("gt engine initialized for the staff API (application_name=bughunt-staff-api)")
        else:
            log.warning(
                "no GT URL configured for the staff API; GT-authoring routes will fail at call time until one is"
            )
        log.info(
            "starting Bug Hunt CTF staff API profile=%s environment=%s",
            settings.profile,
            settings.environment,
        )
        yield
        log.info("staff API shutdown complete")

    app = FastAPI(
        title="Bug Hunt CTF Platform API",
        version="1.0.0",
        lifespan=staff_lifespan,
        dependencies=[Depends(validate_uuid_path_params)],
        docs_url="/v1/docs" if settings.environment == "development" else None,
        openapi_url="/v1/openapi.json" if settings.environment == "development" else None,
    )
    configure_http_stack(app)
    for router in STAFF_ROUTERS:
        app.include_router(router.router, prefix="/v1")
    add_health_endpoint(app, staff_detail=True)
    add_ops_flags_endpoint(app)
    add_readyz_endpoint(app)
    add_root_endpoint(app)
    return app


app = create_staff_app()
