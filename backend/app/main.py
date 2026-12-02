"""TRANSITIONAL combined app — NOT an isolation boundary.

REM-002 Wave 1: production entrypoints switch to ``app.participant_app:app``
(participant API, GT-free by construction) and ``app.staff_app:app``
(staff/admin API) in Wave 4; THIS MODULE IS THEN DELETED.

Until then this shim keeps every legacy entrypoint that still says
``app.main:app`` (Dockerfile ENTRYPOINT, docker-compose api service, systemd
bughunt-api.service, the CI e2e job) working unchanged: it assembles the
participant AND staff router families on one port with today's exact
behavior, including the ``/health?detail=full`` staff branch, ``/readyz``,
``/`` and ``/v1/ops/flags``. It is a compatibility surface only — never a
trust boundary — and the participant/staff split is enforced by the
factories' own tests (backend/tests/test_process_isolation.py), not by this
module.

Today's production gate semantics are preserved verbatim (WAVE_PLAN
amendment 3: no new production deploy cliff): ``validate_production_config``
still requires the ``EVALUATOR_SPLIT=1`` acknowledgment for a production
boot of this merged app. The new fail-closed checks apply to
``app.participant_app`` only, from Wave 1.

Request pipeline (architecture 7.3): request ID -> size/type limits ->
authenticate -> authorize -> validate -> bounded transaction -> audit ->
stable error envelope with request ID. No scoring logic lives in handlers.
The pipeline itself lives in ``app.http_stack`` (shared with both split
factories — no copy-paste drift).
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI

from .config import settings, validate_combined_app_production_config
from .deps import validate_uuid_path_params
from .http_stack import (
    BodyLimitMiddleware,  # noqa: F401  (re-export: existing tests import it from app.main)
    BodySizeLimitMiddleware,  # noqa: F401  (re-export: existing tests import it from app.main)
    _body_size_error_code,  # noqa: F401  (re-export for backward compatibility)
    _body_size_limit,  # noqa: F401  (re-export for backward compatibility)
    _BodyTooLarge,  # noqa: F401  (re-export: existing tests import it from app.main)
    _client_version_lt,  # noqa: F401  (re-export for backward compatibility)
    _error_response,  # noqa: F401  (re-export for backward compatibility)
    _route_body_limit,  # noqa: F401  (re-export for backward compatibility)
    add_health_endpoint,
    add_ops_flags_endpoint,
    add_readyz_endpoint,
    add_root_endpoint,
    configure_http_stack,
    data_error_handler,  # noqa: F401  (re-export: existing tests import it from app.main)
)
from .routers import (
    admin,
    admin_gt,
    admin_levels,
    admin_malpractice,
    announcements,
    auth,
    challenges,
    execution,
    execution_admin,
    leaderboard,
    levels,
    malpractice_events,
    public,
    review,
    state,
    submissions,
    workspace,
    workspace_admin,
)

log = logging.getLogger("bughunt")

# All router families, in today's combined order (participant block, then the
# staff/admin block, with the Wave 1/2 split routers mounted next to the modules
# they were extracted from — admin_gt holds the GT-authoring routes moved out
# of admin.py in Wave 2). Route paths and behaviors are unchanged.
ALL_ROUTERS = (
    public,
    auth,
    state,
    challenges,
    levels,
    submissions,
    leaderboard,
    announcements,
    review,
    admin,
    admin_gt,
    admin_levels,
    # --- v3.6: workspace service routes ---
    workspace,
    workspace_admin,
    admin_malpractice,
    malpractice_events,
    # --- v3.6: execution control plane routes ---
    execution,
    execution_admin,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Fail closed on insecure configuration (REM-025): a production process
    # must never boot on dev secrets / dev DB URLs / an empty CORS allow-list.
    # REM-002 amendment 3: TODAY'S semantics — the EVALUATOR_SPLIT
    # acknowledgment still gates a production boot of this merged app (the
    # check lives in validate_combined_app_production_config; the isolated
    # participant/staff factories use validate_production_config WITHOUT it).
    violations = validate_combined_app_production_config()
    if violations:
        for v in violations:
            log.critical("startup config violation: %s", v)
        raise RuntimeError("Refusing to start in production with insecure configuration: " + "; ".join(violations))
    # REM-002: fail-loud marker so a production boot can never silently run
    # pre-split.  The durable fix is a separate evaluator service that owns
    # the GT credential while this API runs as app_api only (owner decision
    # ADR-007); until the split lands, the warning fires once per process.
    if settings.environment == "production":
        log.warning(
            "REM-002: this TRANSITIONAL combined app still holds the GT credential; production "
            "entrypoints are app.participant_app:app / app.staff_app:app; this module is deleted in Wave 4."
        )
    # GT wiring for legacy dev/CI flows that export DATABASE_URL_GT: the env
    # URL initializes the process's gt engine (idempotent) via the staff app's
    # helper, so the mounted GT-authoring routes keep working exactly as they
    # did with the pre-split lazy engine. No URL -> gt-dependent routes raise
    # at call time (explicit, not ambient).
    from .staff_app import init_staff_gt_engine

    if init_staff_gt_engine(application_name="bughunt-api"):
        log.info("gt engine initialized for the combined app (application_name=bughunt-api)")
    log.info("starting Bug Hunt CTF API profile=%s environment=%s", settings.profile, settings.environment)
    yield
    log.info("shutdown complete")


def create_app() -> FastAPI:
    app = FastAPI(
        title="Bug Hunt CTF Platform API",
        version="1.0.0",
        lifespan=lifespan,
        dependencies=[Depends(validate_uuid_path_params)],
        docs_url="/v1/docs" if settings.environment == "development" else None,
        openapi_url="/v1/openapi.json" if settings.environment == "development" else None,
    )
    configure_http_stack(app)
    for router in ALL_ROUTERS:
        app.include_router(router.router, prefix="/v1")
    # Today's combined endpoints, verbatim: /health with the staff-only
    # ?detail=full branch, /v1/ops/flags (require_staff), /readyz, /.
    add_health_endpoint(app, staff_detail=True)
    add_ops_flags_endpoint(app)
    add_readyz_endpoint(app)
    add_root_endpoint(app)
    return app


app = create_app()
