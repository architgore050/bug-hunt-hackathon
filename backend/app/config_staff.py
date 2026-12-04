"""Staff/admin API process settings (REM-002 Wave 1).

The staff API is a separate process with its own credential boundary: it MAY
hold a GT authoring DSN (``database_url_gt``) which its lifespan passes to
``app.db_gt.init_gt_engine`` (identity-pinned to ``gt_author`` in every
environment — PR final review R1 NOTE-2). This module is imported only by
the staff app; the participant app must never import it — enforced by the
participant startup checks and the import-graph tests (the transitional
combined shim that also imported it was deleted in Wave 4).

The default env name stays ``DATABASE_URL_GT``: the PROCESS BOUNDARY, not the
variable name, separates the staff authoring credential from the evaluator's
reader credential (WAVE_PLAN §3.3). The participant process forbids the name
entirely, so a shared environment cannot smuggle it in.
"""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class StaffSettings(BaseSettings):
    """Process-specific settings for the staff/admin API.

    Only the GT URL lives here; every participant-safe field (CORS, limits,
    auth knobs) is shared through ``app.config.settings`` so the two apps can
    never drift on the request contract.
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # GT authoring DSN — identity-pinned to the gt_author role in every
    # environment (Wave 3 + PR final review R1 NOTE-2; the legacy gt_admin
    # credential is refused at boot). Empty means "this staff process has no
    # GT access": the app still constructs and its non-GT routes work, but
    # gt-dependent routes raise at call time. Tests that need GT inject the
    # URL via the constructor, never via the env.
    database_url_gt: str = ""


def get_staff_settings(database_url_gt: str | None = None) -> StaffSettings:
    """Build staff settings; an explicit param ALWAYS wins over the env.

    Constructor injection is how tests and explicit entrypoints pass the DSN
    (``get_staff_settings(database_url_gt=GT_URL)``); operators use the
    ``DATABASE_URL_GT`` environment variable. pydantic-settings gives init
    kwargs precedence over env values, so an explicit param is authoritative.
    """
    if database_url_gt is not None:
        return StaffSettings(database_url_gt=database_url_gt)
    return StaffSettings()
