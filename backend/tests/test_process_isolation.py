"""REM-002 Wave 1 process-isolation tests (NO database required).

Structural proof that the participant app cannot import, configure or
register anything GT/privileged, and that gt access is explicit per process.
Every test here runs without PostgreSQL: subprocesses get a dummy
DATABASE_URL_APP, SQLAlchemy engines are constructed lazily and never
connected, and the fail-closed checks are pure Python. CI runs this file in
the dedicated `process-isolation` job with NO database service; it also runs
inside the normal shards' environment unchanged.
"""

from __future__ import annotations

import ast
import os
import pathlib
import subprocess
import sys

import pytest
from app import config

BACKEND = pathlib.Path(__file__).resolve().parent.parent
# Nothing listens here; engines are created (lazily) but never connected.
DUMMY_APP_URL = "postgresql+psycopg://app_api:dummy@127.0.0.1:5499/no_such_db"

# Names that must never be present in a participant process environment.
FORBIDDEN_ENV_CASES = [
    ("DATABASE_URL_GT", "postgresql+psycopg://gt_admin:forbidden-value@127.0.0.1:5499/x"),
    ("DATABASE_URL_ADMIN", "postgresql+psycopg://pgadmin:forbidden-value@127.0.0.1:5499/x"),
    ("EVALUATOR_SPLIT", "1"),
    ("GT_ADMIN_PASSWORD", "forbidden-value"),
    ("GT_READER_PASSWORD", "forbidden-value"),
    ("GT_AUTHOR_PASSWORD", "forbidden-value"),
    # Pattern rule: any *GT* name (case-insensitive) or GT_ prefix is refused.
    ("MY_GT_FLAG", "forbidden-value"),
    ("gt_reader_token", "forbidden-value"),
]

BOOT_SNIPPET = """\
import app.participant_app as pa
from fastapi.testclient import TestClient
with TestClient(pa.app):
    pass
print("BOOTED")
"""


def _subprocess_env(**extra: str) -> dict[str, str]:
    """A participant-process-like environment: no GT-flavored variables."""
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in config.FORBIDDEN_PARTICIPANT_ENV_EXACT and "GT" not in k.upper() and not k.upper().startswith("GT_")
    }
    env.pop("EVALUATOR_SPLIT", None)
    env["DATABASE_URL_APP"] = DUMMY_APP_URL
    env.update(extra)
    return env


def _run(code: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(BACKEND),
        env=env if env is not None else _subprocess_env(),
        capture_output=True,
        text=True,
        timeout=90,
    )


# --- participant app: clean boot ------------------------------------------------


def test_participant_app_boots_in_clean_env():
    """Full startup (lifespan included) succeeds with no GT variables set."""
    result = _run(BOOT_SNIPPET)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "BOOTED" in result.stdout


# --- import graph ---------------------------------------------------------------


def test_participant_import_graph_excludes_gt_modules():
    """Importing + creating the participant app loads no privileged module."""
    code = """\
import sys
import app.participant_app as pa
pa.create_participant_app()
forbidden_prefixes = ("app.routers.admin", "app.evaluator")
forbidden_exact = {
    "app.db_gt",
    "app.models_gt",
    "app.routers.review",
    "app.routers.workspace_admin",
    "app.routers.execution_admin",
}
loaded = [
    m
    for m in sys.modules
    if m in forbidden_exact or m.startswith(forbidden_prefixes)
]
assert not loaded, "participant import graph loaded privileged modules: %s" % sorted(loaded)
print("CLEAN")
"""
    result = _run(code)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "CLEAN" in result.stdout


# --- route registry -------------------------------------------------------------


def test_participant_router_registry_excludes_privileged_paths():
    """No staff/admin/review/ops/testing route is registered on the participant app.

    Uses the shared lazy-include-resolving walker (config.iter_route_signatures)
    so the check cannot pass vacuously on FastAPI >= 0.165, where
    include_router mounts routes lazily.
    """
    import app.participant_app as pa

    signatures = config.iter_route_signatures(pa.app)
    assert signatures, "route walker resolved no participant routes (check would pass vacuously)"
    for method, path in signatures:
        assert not any(path.startswith(prefix) for prefix in config.FORBIDDEN_PARTICIPANT_ROUTE_PREFIXES), (
            f"privileged route registered on participant app: {method} {path}"
        )
        assert (method, path) not in config.FORBIDDEN_PARTICIPANT_ROUTES, (
            f"staff route registered on participant app: {method} {path}"
        )


def test_staff_paths_404_on_participant_app():
    """Staff paths 404 by construction on the participant app (never 401/403/redirect)."""
    import app.participant_app as pa
    from fastapi.testclient import TestClient

    client = TestClient(pa.app)  # routing facts only; lifespan proven in subprocesses
    for path in (
        "/v1/admin/events",
        "/v1/admin/challenges/00000000-0000-0000-0000-000000000000/ground-truth/flags",
        "/v1/review/queue",
        "/v1/ops/flags",
        "/v1/testing/health",
    ):
        response = client.get(path)
        assert response.status_code == 404, (path, response.status_code)
    response = client.post("/v1/execution/jobs/00000000-0000-0000-0000-000000000000/cancel")
    assert response.status_code == 404, response.status_code


def test_participant_health_has_no_staff_detail_branch():
    """The participant /health is the public probe: no worker/queue signals.

    Runs without a database (probe reports degraded) — the assertion is that
    the staff-only detail payload never appears, not that the DB is up.
    """
    import app.participant_app as pa
    from fastapi.testclient import TestClient

    client = TestClient(pa.app)
    response = client.get("/health", params={"detail": "full"})
    assert response.status_code in (200, 503)
    body = response.json()
    assert "jobs" not in body
    assert "worker_lease_owners" not in body
    assert "scheduler_leader_lock" not in body


# --- settings -------------------------------------------------------------------


def test_participant_settings_have_no_gt_fields():
    """The shared Settings object is participant-safe: GT/admin fields deleted."""
    forbidden = {"database_url_gt", "database_url_admin", "gt_credential_required", "evaluator_split_acknowledged"}
    fields = set(config.Settings.model_fields)
    assert not fields & forbidden, f"GT fields still on shared Settings: {sorted(fields & forbidden)}"


# --- fail-closed startup --------------------------------------------------------


@pytest.mark.parametrize(("name", "value"), FORBIDDEN_ENV_CASES)
def test_participant_startup_forbidden_env_fails_closed(name, value):
    """Any forbidden environment variable aborts participant startup (nonzero exit)."""
    result = _run(BOOT_SNIPPET, env=_subprocess_env(**{name: value}))
    assert result.returncode != 0, f"participant app booted with {name} set"
    combined = result.stdout + result.stderr
    assert "BOOTED" not in result.stdout
    # The violation message names the variable but never echoes its value.
    # (Short values like EVALUATOR_SPLIT=1 appear incidentally in tracebacks,
    # so the leak assertion only applies to distinctive canary values.)
    assert name in combined, f"startup error does not name the forbidden variable {name}: {combined[-800:]}"
    if len(value) >= 12:
        assert value not in combined, "startup error leaked the forbidden variable's VALUE"


# --- gt engine boundary ---------------------------------------------------------


def test_gt_engine_unavailable_in_participant_process():
    """gt_session raises unless the process entrypoint called init_gt_engine."""
    code = """\
from app.db_gt import gt_session
try:
    with gt_session():
        pass
except RuntimeError as e:
    print("RAISED:", e)
else:
    raise SystemExit("gt_session did not raise without init_gt_engine")
"""
    result = _run(code)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "gt engine not initialized" in result.stdout


def test_gt_engine_accessor_raises_before_init():
    code = """\
from app.db_gt import get_gt_engine
try:
    get_gt_engine()
except RuntimeError:
    print("ok")
else:
    raise SystemExit("get_gt_engine did not raise before init")
"""
    result = _run(code)
    assert result.returncode == 0, result.stdout + result.stderr


def test_gt_engine_init_is_idempotent_per_process():
    """A second init_gt_engine call never replaces the initialized engine."""
    code = """\
from app.db_gt import get_gt_engine, init_gt_engine
init_gt_engine("postgresql+psycopg://gt_admin:first@127.0.0.1:5499/none", "probe")
first = get_gt_engine()
init_gt_engine("postgresql+psycopg://gt_admin:second@127.0.0.1:5499/other", "probe2")
assert get_gt_engine() is first, "re-init replaced the engine"
assert first.url.username == "gt_admin"
print("ok")
"""
    result = _run(code)
    assert result.returncode == 0, result.stdout + result.stderr


# --- evaluator worker wiring ------------------------------------------------------


def test_evaluator_worker_refuses_to_start_without_gt_url():
    """worker.main() initializes the gt engine explicitly or fails fast."""
    code = "import worker\nworker.main()\n"
    result = _run(code)
    assert result.returncode != 0
    combined = result.stdout + result.stderr
    assert "DATABASE_URL_GT" in combined


def test_evaluator_worker_initializes_gt_engine_with_process_label():
    """worker.main() passes the bughunt-evaluator application_name to init_gt_engine."""
    source = (BACKEND / "worker.py").read_text()
    tree = ast.parse(source)
    labels = [
        node.args[1].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and getattr(node.func, "id", "") == "init_gt_engine"
        and len(node.args) >= 2
        and isinstance(node.args[1], ast.Constant)
    ]
    assert "bughunt-evaluator" in labels, f"worker.py does not init the gt engine as bughunt-evaluator: {labels}"


# --- hidden-test runner env scrub (contract with agent B) ------------------------


def test_hidden_test_runner_env_is_scrubbed(monkeypatch):
    """The hidden-test runner child process env is an allowlist (PATH/LANG/TZ/HOME).

    Agreed Wave 1 contract: ``app.routers.levels`` exports
    ``_build_runner_env()`` which returns the subprocess environment for the
    hidden-test runner. Participant-triggered children must never inherit
    DATABASE_URL*/JWT_SECRET or any other privileged variable.
    """
    from app.routers import levels

    assert hasattr(levels, "_build_runner_env"), (
        "app.routers.levels must export _build_runner_env() (agreed Wave 1 contract); "
        "the hidden-test runner subprocess env scrub is missing"
    )
    # Poison the environment the way a merged dev process would carry it.
    monkeypatch.setenv("DATABASE_URL_GT", "postgresql+psycopg://gt_admin:SECRETVALUE@127.0.0.1/db")
    monkeypatch.setenv("DATABASE_URL_APP", "postgresql+psycopg://app_api:SECRETVALUE@127.0.0.1/db")
    monkeypatch.setenv("DATABASE_URL_ADMIN", "postgresql+psycopg://pgadmin@127.0.0.1/db")
    monkeypatch.setenv("JWT_SECRET", "secret-jwt-value")
    monkeypatch.setenv("EVALUATOR_SPLIT", "1")
    env = levels._build_runner_env()
    assert isinstance(env, dict)
    assert set(env) <= {"PATH", "LANG", "TZ", "HOME"}, f"runner env carries non-allowlisted keys: {sorted(env)}"
    for key, value in env.items():
        assert "SECRETVALUE" not in str(value), f"runner env leaked a value via {key}"
        assert "secret-jwt-value" not in str(value), f"runner env leaked the JWT secret via {key}"


# --- gt import allowlist (repo-wide AST scan) -------------------------------------


def test_gt_session_import_allowlist():
    """Only the allowlisted modules may import db_gt or reference gt_session."""
    allowed = {
        "app/db_gt.py",
        "app/routers/admin.py",  # until Wave 2 moves the GT handlers to admin_gt.py
        "app/routers/admin_gt.py",  # future (Wave 2)
        "app/evaluator.py",
        "app/evaluator_level.py",
        "seed.py",
        "worker.py",
        "evaluator_worker.py",
        "app/staff_app.py",
        "app/config_evaluator.py",
    }
    scanned = sorted(str(p.relative_to(BACKEND)) for p in BACKEND.rglob("*.py") if "__pycache__" not in p.parts)
    files = [p for p in scanned if p.startswith("app/") or "/" not in p]
    assert files, "AST scan found no backend sources"
    violations = []
    for rel in files:
        if rel in allowed:
            continue
        tree = ast.parse((BACKEND / rel).read_text(), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "db_gt" or alias.name == "app.db_gt" or alias.name.endswith(".db_gt"):
                        violations.append(f"{rel}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if module == "db_gt" or module == "app.db_gt" or module.endswith(".db_gt"):
                    violations.append(f"{rel}: from {module} import ...")
                for alias in node.names:
                    if alias.name == "db_gt":
                        violations.append(f"{rel}: from {module} import db_gt")
                    if alias.name == "gt_session":
                        violations.append(f"{rel}: from {module} import gt_session")
            elif isinstance(node, ast.Name) and node.id == "gt_session":
                violations.append(f"{rel}: references gt_session")
            elif isinstance(node, ast.Attribute) and node.attr == "gt_session":
                violations.append(f"{rel}: references .gt_session")
    assert not violations, "modules importing db_gt / referencing gt_session outside the allowlist:\n" + "\n".join(
        violations
    )


# --- composite integrity: participant + staff == combined shim --------------------


def _route_signatures(app) -> set[tuple[str, str]]:
    """All registered (method, path) signatures, lazy includes resolved."""
    return set(config.iter_route_signatures(app))


def test_composite_apps_cover_the_combined_shim_routes():
    """The participant + staff route sets must equal the transitional shim's.

    Keeps the gateway-simulating composite test client honest: any route the
    legacy entrypoint serves must exist on exactly one of the split apps, so
    no capability silently disappears (or appears twice with drift) in the
    Wave 1/2 router moves.
    """
    import app.main as main_module
    import app.participant_app as participant_module
    import app.staff_app as staff_module

    shim = _route_signatures(main_module.app)
    split = _route_signatures(participant_module.app) | _route_signatures(staff_module.app)
    missing_on_split = sorted(shim - split)
    extra_on_split = sorted(split - shim)
    assert not missing_on_split, f"routes on the combined shim missing from participant+staff: {missing_on_split}"
    assert not extra_on_split, f"routes on participant+staff missing from the combined shim: {extra_on_split}"


def test_staff_app_registers_staff_endpoints_without_gt():
    """The staff app constructs (no GT URL needed) and registers staff endpoints."""
    from app.staff_app import create_staff_app

    staff_app = create_staff_app()
    signatures = _route_signatures(staff_app)
    assert ("GET", "/v1/admin/events") in signatures
    assert ("GET", "/v1/ops/flags") in signatures
    assert ("GET", "/v1/review/queue") in signatures
