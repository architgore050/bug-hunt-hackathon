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
    """A participant-process-like environment: no GT-flavored variables.

    Uses the SAME matcher as the production startup check
    (config.is_forbidden_participant_env) so test scrubbing can never drift
    from the real rule (W1-R2-a MINOR-3).
    """
    env = {k: v for k, v in os.environ.items() if not config.is_forbidden_participant_env(k)}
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
        "app/routers/admin_gt.py",  # GT-authoring endpoints (Wave 2 move out of admin.py)
        "app/gt_authoring.py",  # GT-authoring helpers (two-session boundary; no direct gt import today)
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


# --- GT authoring module isolation (Wave 2) ---------------------------------------


def _iter_import_targets(tree: ast.AST, rel: str):
    """Yield every dotted module name ``rel``'s AST can possibly import.

    Relative imports (``from ..gt_authoring import x``) are resolved against
    the file's own package, so targets are comparable across modules. Targets
    include both the imported module itself and ``module.name`` pairs (an
    ``from X import Y`` may import the submodule X.Y).
    """
    parts = rel.removesuffix(".py").split("/")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = parts[:-1]  # the file's package
                drop = node.level - 1
                if drop > len(base):
                    continue  # relative import above the repo root — not a local module
                base = base[: len(base) - drop]
            else:
                base = []
            module_parts = base + ([node.module] if node.module else [])
            if not module_parts:
                continue
            module = ".".join(module_parts)
            yield module
            for alias in node.names:
                yield f"{module}.{alias.name}"


def _module_file(dotted: str):
    """Map a dotted module name to its backend source file, if it exists."""
    candidate = BACKEND / (dotted.replace(".", "/") + ".py")
    return candidate if candidate.is_file() else None


def _local_import_graph(entry_rel: str) -> set[str]:
    """All backend files transitively importable from ``entry_rel`` (AST walk)."""
    seen: set[str] = set()
    stack = [entry_rel]
    while stack:
        rel = stack.pop()
        if rel in seen:
            continue
        seen.add(rel)
        tree = ast.parse((BACKEND / rel).read_text(), filename=rel)
        for target in _iter_import_targets(tree, rel):
            module_file = _module_file(target)
            if module_file is not None:
                stack.append(str(module_file.relative_to(BACKEND)))
    return seen


def test_gt_authoring_isolated_from_participant_and_admin_modules():
    """REM-002 Wave 2: ``app/routers/admin_gt.py`` is GT authoring's only home.

    (a) No backend module may import ``app.routers.admin_gt`` except the staff
        app factory and the transitional combined shim (deleted in Wave 4) —
        in particular the mixed admin router (``app/routers/admin.py``) must
        NOT regain GT capability by importing it.
    (b) The participant app's import graph has no path to GT authoring:
        transitively walking every local import from ``app/participant_app.py``
        reaches neither ``app/routers/admin_gt.py`` nor ``app/gt_authoring.py``.
    """
    allowed_importers = {
        "app/staff_app.py",  # the staff app factory (STAFF_ROUTERS mount)
        "app/main.py",  # transitional combined shim — deleted in Wave 4
    }
    scanned = sorted(str(p.relative_to(BACKEND)) for p in BACKEND.rglob("*.py") if "__pycache__" not in p.parts)
    files = [p for p in scanned if p.startswith("app/") or "/" not in p]
    assert files, "AST scan found no backend sources"
    importers = []
    for rel in files:
        tree = ast.parse((BACKEND / rel).read_text(), filename=rel)
        if any(
            t == "app.routers.admin_gt" or t.startswith("app.routers.admin_gt.")
            for t in _iter_import_targets(tree, rel)
        ):
            importers.append(rel)
    assert "app/routers/admin.py" not in importers, (
        "the mixed admin router must NOT import admin_gt (GT capability stays in admin_gt.py)"
    )
    unexpected = sorted(set(importers) - allowed_importers)
    assert not unexpected, f"app.routers.admin_gt imported outside the staff factory/shim: {unexpected}"
    assert "app/staff_app.py" in importers, "the staff app factory must mount admin_gt"

    reachable = _local_import_graph("app/participant_app.py")
    forbidden = {"app/routers/admin_gt.py", "app/gt_authoring.py"}
    leaked = sorted(forbidden & reachable)
    assert not leaked, f"participant import graph reaches GT authoring modules: {leaked}"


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


# --- Wave 1 review round 1 regression tests (W1-R1-a / W1-R1-b findings) ----


def test_participant_app_boots_in_production_config():
    """W1-R1-a/b MAJOR-1: the participant app MUST be bootable in production.

    Pre-fix deadlock: validate_production_config required EVALUATOR_SPLIT=1 in
    production while validate_participant_startup forbids that variable in
    every environment — the isolated participant app could never boot in
    production while the GT-holding combined shim could. The acknowledgment
    now applies to the combined shim only.
    """
    code = "\n".join(
        [
            "import os, sys",
            "sys.path.insert(0, '.')",
            # A realistic production participant configuration: real secret, "
            # real app DSN, deployed origin — and NO GT variables at all.
            "os.environ.update({",
            "    'ENVIRONMENT': 'production',",
            "    'PROFILE': 'd1-free-vm',",
            "    'JWT_SECRET': 'prod-secret-0123456789abcdef0123456789abcdef',",
            "    'DATABASE_URL_APP': 'postgresql+psycopg://app_api:prod-pass@db.internal:5432/bughunt',",
            "    'FRONTEND_ORIGIN': 'https://bughunt.example.com',",
            "})",
            "for forbidden in ('DATABASE_URL_GT', 'DATABASE_URL_ADMIN', 'EVALUATOR_SPLIT'):",
            "    os.environ.pop(forbidden, None)",
            "from fastapi.testclient import TestClient",
            "import app.participant_app as pa",
            "# Entering the TestClient context runs the FULL lifespan (both",
            "# production validation and the REM-002 fail-closed checks).",
            "# /health would 503 here because no database exists in this",
            "# subprocess — boot success is the assertion, not DB health.",
            "with TestClient(pa.app):",
            "    pass",
            "print('participant production boot OK')",
        ]
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=pathlib.Path(__file__).resolve().parent.parent,
        capture_output=True,
        text=True,
        timeout=60,
        env=_subprocess_env(),
    )
    assert proc.returncode == 0, f"participant app failed to boot in production:\n{proc.stderr[-2000:]}"
    assert "participant production boot OK" in proc.stdout


def test_evaluator_split_acknowledgment_is_shim_only():
    """W1-R1-a/b MAJOR-1: validate_production_config must NOT contain the
    EVALUATOR_SPLIT requirement (participant/staff factories call it); only
    validate_combined_app_production_config (the transitional shim) does."""
    import inspect

    src = inspect.getsource(config.validate_production_config)
    assert 'os.environ.get("EVALUATOR_SPLIT"' not in src, (
        "participant/staff production gate must not require the acknowledgment"
    )
    combined_src = inspect.getsource(config.validate_combined_app_production_config)
    assert 'os.environ.get("EVALUATOR_SPLIT"' in combined_src, (
        "the combined shim gate must keep the acknowledgment until Wave 4"
    )
    # And the two gates diverge exactly as designed: combined = participant gate + ack.
    assert config.validate_combined_app_production_config.__doc__ is not None


def test_route_scan_detects_mounted_subapplication():
    """W1-R1-a MAJOR-2 + W1-R2-a MAJOR-2: the fail-closed route check must
    not be blind to Mount objects — direct mounts, mounts nested INSIDE an
    included router, and bare Router/Host objects are all violations even
    though no top-level route path starts with /v1/admin."""
    from app.routers import admin  # privileged router available in the test process
    from fastapi import APIRouter, FastAPI
    from starlette.routing import Router

    # (a) direct mount under an arbitrary prefix
    victim = FastAPI()
    victim.mount("/internal", admin.router)
    violations = config.validate_participant_startup(victim)
    assert any("non-standard route object" in v and "Mount" in v for v in violations), violations

    # (b) mount nested inside an included router (escapes naive top-level walks)
    victim2 = FastAPI()
    smuggler = APIRouter()
    smuggler.mount("/gt-leak", admin.router)
    victim2.include_router(smuggler, prefix="/v1")
    violations2 = config.validate_participant_startup(victim2)
    assert any("non-standard route object" in v for v in violations2), (
        f"mount inside included router not detected: {violations2}"
    )

    # (c) bare Router appended directly to the route list
    victim3 = FastAPI()
    victim3.router.routes.append(Router())
    violations3 = config.validate_participant_startup(victim3)
    assert any("non-standard route object" in v and "Router" in v for v in violations3), violations3

    # The real apps must produce zero anomalies.
    from app import participant_app as pa_module

    assert config.iter_nonstandard_route_objects(pa_module.app) == []


def test_combined_shim_refuses_dev_gt_credential_in_production(monkeypatch):
    """W1-R2-a MAJOR-1: the transitional combined shim must keep the
    pre-split production sentinel — it inits the GT engine via
    init_staff_gt_engine, which now performs the DSN validation, so a
    production boot with the dev GT credential is refused."""
    from app.config import validate_gt_dsn_for_production
    from app.staff_app import init_staff_gt_engine

    monkeypatch.setattr(config.settings, "environment", "production", raising=False)
    try:
        import pytest as _pytest

        with _pytest.raises(RuntimeError, match="insecure GT configuration"):
            init_staff_gt_engine(
                "postgresql+psycopg://gt_admin:gt_admin_dev@127.0.0.1:5434/bughunt",
                application_name="bughunt-api",
            )
        # Sanity: the validator itself is the source of the refusal.
        assert validate_gt_dsn_for_production(
            "postgresql+psycopg://gt_admin:gt_admin_dev@127.0.0.1:5434/bughunt", process_name="x"
        )
    finally:
        monkeypatch.setattr(config.settings, "environment", "development", raising=False)


def test_evaluator_worker_validates_gt_dsn(monkeypatch):
    """W1-R2-a MAJOR-3 / W1-R2-b MINOR-1: the evaluator worker entrypoint
    refuses a production boot on the dev-only GT credential (worker.main
    validates before init_gt_engine)."""
    import worker as worker_module

    class _FakeEvaluatorSettings:
        database_url_gt = "postgresql+psycopg://gt_admin:gt_admin_dev@127.0.0.1:5434/bughunt"

    monkeypatch.setattr(config.settings, "environment", "production", raising=False)
    monkeypatch.setattr(worker_module, "get_evaluator_settings", lambda: _FakeEvaluatorSettings())
    # worker.main would run the whole job loop on success; SystemExit proves
    # the refusal happens before any loop/DB work starts.
    with pytest.raises(SystemExit, match="insecure GT configuration"):
        worker_module.main()


def test_forbidden_env_scan_uses_token_boundaries():
    """W1-R1-a MINOR-3/4, W1-R1-b MINOR-4: GROUND_TRUTH_* spellings are
    forbidden; innocent names containing the letters GT (PGTARGETSESSIONATTRS,
    TARGET, PGTZ) must NOT brick the participant boot."""
    from app.config import _forbidden_env_violations

    base = {"PATH": "/usr/bin", "HOME": "/root", "TARGET": "release", "PGTZ": "UTC", "PGTARGETSESSIONATTRS": "primary"}
    monkeypatch_env = {**os.environ}
    for name in ("TARGET", "PGTZ", "PGTARGETSESSIONATTRS"):
        monkeypatch_env.pop(name, None)
    monkeypatch_env.update(base)
    original = os.environ.copy()
    try:
        os.environ.clear()
        os.environ.update(monkeypatch_env)
        assert _forbidden_env_violations() == [], "innocent GT-letter variables must not be flagged"
        os.environ["GROUND_TRUTH_DB"] = "postgresql://x/y"
        os.environ["GT_URL"] = "postgresql://x/y"
        os.environ["SECRET_FOR_GT"] = "x"
        flagged = _forbidden_env_violations()
        assert any("GROUND_TRUTH_DB" in v for v in flagged)
        assert any("GT_URL" in v for v in flagged)
        assert any("SECRET_FOR_GT" in v for v in flagged)
    finally:
        os.environ.clear()
        os.environ.update(original)


def test_evaluator_prefixed_modules_are_forbidden():
    """W1-R1-a MINOR-5: any app.evaluator* module in sys.modules is a
    participant startup violation (prefix match, not just exact names)."""
    import types

    from fastapi import FastAPI

    fake = types.ModuleType("app.evaluator_future_helper")
    try:
        sys.modules["app.evaluator_future_helper"] = fake
        # Module checks run when an app instance is passed (as the lifespan does).
        violations = config.validate_participant_startup(FastAPI())
        assert any("app.evaluator_future_helper" in v for v in violations)
    finally:
        sys.modules.pop("app.evaluator_future_helper", None)


def test_staff_app_refuses_dev_gt_credential_in_production(monkeypatch):
    """W1-R1-b MAJOR-3: a production staff app must refuse to boot on the
    dev-only GT DSN (sentinel check moved to the process-specific settings)."""
    from app.config import validate_gt_dsn_for_production

    monkeypatch.setattr(config.settings, "environment", "production", raising=False)
    try:
        violations = validate_gt_dsn_for_production(
            "postgresql+psycopg://gt_admin:gt_admin_dev@127.0.0.1:5434/bughunt", process_name="staff-api"
        )
        assert violations, "dev GT DSN must be refused in production"
        violations = validate_gt_dsn_for_production(
            "postgresql+psycopg://gt_author:prod-pass@db.internal:5432/bughunt", process_name="staff-api"
        )
        assert violations == [], f"legit production GT DSN refused: {violations}"
    finally:
        monkeypatch.setattr(config.settings, "environment", "development", raising=False)


# --- W23-R2-a M1 / W23-R2-b: evaluator identity pinning regression tests ----


def test_evaluator_pinning_rejects_wrong_app_role(monkeypatch):
    """The evaluator entrypoint must refuse a DATABASE_URL_APP whose role is
    not evaluator_app (e.g. the broad app_api credential)."""
    import evaluator_worker

    class _S:
        database_url_app = "postgresql+psycopg://app_api:pw@127.0.0.1:5499/bughunt"
        database_url_gt = "postgresql+psycopg://gt_reader:pw@127.0.0.1:5499/bughunt"

    # evaluator_worker imported the function into its own namespace — patch
    # THAT reference (patching the source module would not affect it).
    monkeypatch.setattr(evaluator_worker, "get_evaluator_settings", lambda: _S())
    with pytest.raises(SystemExit, match="identity pinning failed"):
        evaluator_worker.main()


def test_evaluator_pinning_rejects_identity_override_query(monkeypatch):
    """A ?user= query parameter overrides the psycopg connect role and would
    silently bypass pinning — such DSNs are rejected outright (W23-R2-a M1)."""
    from app.config import dsn_has_identity_override

    assert dsn_has_identity_override("postgresql://evaluator_app:pw@h/db?user=app_api")
    assert dsn_has_identity_override("postgresql://evaluator_app:pw@h/db?username=app_api")
    assert not dsn_has_identity_override("postgresql://evaluator_app:pw@h/db?options=-c%20timezone%3DUTC")
    assert not dsn_has_identity_override("postgresql://evaluator_app:pw@h/db")


def test_evaluator_pinning_decodes_percent_encoded_roles():
    """A percent-encoded username must still compare equal to the pinned
    role (no false positives from encoding)."""
    from app.config import _dsn_role

    assert _dsn_role("postgresql+psycopg://evaluator%5Fapp:pw@h/db") == "evaluator_app"
    assert _dsn_role("postgresql+psycopg://app%5Fapi:pw@h/db") == "app_api"
    assert _dsn_role("not a url") == ""
