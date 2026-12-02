"""Evaluator worker process settings (REM-002 Wave 1).

The evaluator worker is a separate process whose GT access is READ-ONLY
(scoring reads gt_bugs/gt_aliases/gt_locations/gt_flags; no GT writes
anywhere in evaluator code — WAVE0_RECON §3). Its DSN is intentionally a
distinct settings object from the staff authoring one: Wave 3 binds it to
the ``gt_reader`` role. Importing this module in the participant process is
a startup violation; importing it in the worker is the required wiring.

The default env name stays ``DATABASE_URL_GT`` (WAVE_PLAN §3.3): the process
boundary, not the variable name, separates the evaluator's reader credential
from the staff authoring credential.
"""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class EvaluatorSettings(BaseSettings):
    """Process-specific settings for the evaluator worker."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # GT reader DSN (gt_reader role in Wave 3; today gt_admin). Empty means
    # the worker cannot read ground truth and refuses to start.
    database_url_gt: str = ""


def get_evaluator_settings(database_url_gt: str | None = None) -> EvaluatorSettings:
    """Build evaluator settings; an explicit param ALWAYS wins over the env."""
    if database_url_gt is not None:
        return EvaluatorSettings(database_url_gt=database_url_gt)
    return EvaluatorSettings()
