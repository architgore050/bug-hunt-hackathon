"""Pytest fixtures: isolated bughunt_test database, seeded once per session.

REM-002 Wave 1 process model in tests: the pytest process no longer carries
GT/admin database URLs in its environment (the participant app fails closed
on them). GT access flows through explicit URLs instead:

- ``seeded_db`` seeds with explicit URL parameters (seed.main(reset=True,
  app_url=..., gt_url=..., admin_url=...));
- the session-scoped ``_gt_engine`` fixture initializes the in-process gt
  engine (``db_gt.init_gt_engine(GT_URL, "bughunt-test")``) for everything
  that needs GT in-process (worker_drain evaluation, scoring, evaluator and
  direct gt_session tests);
- ``staff_client`` builds the staff app with a constructor-injected GT URL
  (never the environment).

The ``client`` fixture is a gateway-simulating COMPOSITE client (mirrors the
production API gateway): it holds both apps and dispatches each request to
the staff app iff the request matches one of the staff app's actually
registered routes (path template + method — self-maintaining, no hardcoded
prefix list), else to the participant app. This keeps the staff-path test
files passing unchanged while the real apps are split. The fail-closed
participant lifespan checks are exercised in fresh subprocesses by
tests/test_process_isolation.py, NOT here: the pytest process deliberately
imports every module (all apps, worker handlers) and so cannot represent a
clean participant process.
"""

from __future__ import annotations

import os
import pathlib
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
BACKEND = REPO_ROOT / "backend"
sys.path.insert(0, str(BACKEND))

TEST_DB = os.environ.get("TEST_DB", "bughunt_test")
# Port follows PGPORT (dev cluster default 5434; the CI service container
# exports PGPORT=5433). Keep scripts/dev_db.sh and backend/.env in sync.
PGPORT = os.environ.get("PGPORT", "5434")
APP_URL = f"postgresql+psycopg://app_api:app_api_dev@127.0.0.1:{PGPORT}/{TEST_DB}?options=-c%20timezone%3DUTC"
# REM-002 Wave 3 identity switch: the in-process test GT engine now runs as
# the STAFF AUTHORING identity (gt_author: SELECT/INSERT/UPDATE on the five
# authoring tables + audit writer), exactly like the staff app's GT session —
# tests write GT through gt_session()/staff_client the way the staff process
# does, and the evaluator's read paths (gt_bugs/gt_aliases/gt_locations/
# gt_flags SELECTs) are covered by that same grant set. The narrower
# gt_reader/gt_admin/evaluator_app/admin_api identities are proven by direct
# per-role psycopg connections in tests/test_db_role_grants.py and
# tests/test_gt_isolation.py.
GT_URL = f"postgresql+psycopg://gt_author:gt_author_dev@127.0.0.1:{PGPORT}/{TEST_DB}?options=-c%20timezone%3DUTC"
# F-D-06/07 (DB-5): the seed reset's TRUNCATE statements and the audit.entries
# cleanup run on the privileged owner role (pgadmin, trust auth locally and in
# the CI service container), never on the app_api runtime role.
ADMIN_URL = f"postgresql+psycopg://pgadmin@127.0.0.1:{PGPORT}/{TEST_DB}?options=-c%20timezone%3DUTC"

os.environ["DATABASE_URL_APP"] = APP_URL
os.environ["ENVIRONMENT"] = "development"
os.environ["JWT_SECRET"] = "test-secret-not-for-production-0123456789abcdef32bytes"
# REM-002 Wave 1: the pytest process must be a GT-free ENVIRONMENT (the
# participant app's fail-closed startup rejects these names in every
# environment). GT/admin access in tests goes through the explicit URLs
# above, never through ambient env vars; inherited values from a developer
# shell are removed so the participant-side fixtures behave deterministically.
for _forbidden_env in ("DATABASE_URL_GT", "DATABASE_URL_ADMIN", "EVALUATOR_SPLIT"):
    os.environ.pop(_forbidden_env, None)


def _flag_manifest_in_sync(plaintext_path: pathlib.Path, manifest_path: pathlib.Path) -> bool:
    """True when the hash manifest exists and its hashes match the plaintexts
    under the current JWT_SECRET (version-0 semantics: the raw jwt_secret is the
    HMAC key). A missing or stale manifest, for example one generated under a
    different JWT_SECRET or an older packaging run, returns False so the
    bootstrap regenerates it instead of leaving a leftover artifact behind.
    """
    import hashlib
    import hmac
    import json

    if not plaintext_path.exists() or not manifest_path.exists():
        return False
    secret = os.environ.get("JWT_SECRET", "dev-only-insecure-secret-replace-me")
    fingerprint = hashlib.sha256(secret.encode()).hexdigest()[:16]
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        plaintext = json.loads(plaintext_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if manifest.get("secret_fingerprint") != fingerprint:
        return False
    hashes = {row.get("flag_key"): row.get("code_hash") for row in manifest.get("flags", [])}
    for row in plaintext.get("flags", []):
        expected = hmac.new(secret.encode(), row["plaintext"].strip().encode(), hashlib.sha256).hexdigest()
        if hashes.get(row["flag_key"]) != expected:
            return False
    return True


def _ensure_packaging_flag_manifests() -> None:
    """AUD-041: flag material is untracked packaging output, not repo files.

    The side quest plaintexts, FLAG-1 and the build-time hash manifest live in
    untracked organizer-only files that scripts/build_marina_challenge.py
    produces. Seeding (and the tests that submit flag codes) need them to exist
    and to agree with each other, so a fresh checkout bootstraps them here
    exactly like the database bootstrap below keeps bare `pytest` working. A
    missing or stale hash manifest (for example one left over from a different
    JWT_SECRET or an older packaging run) is regenerated so the consistency test
    does not fail on a leftover artifact. Values generated this way are fresh
    random event flags; they never print and never get committed.
    """
    needed = [
        REPO_ROOT / "organizer" / "sidequest-plaintext.json",
        REPO_ROOT / "organizer" / "flag-1-plaintext.json",
        REPO_ROOT / "organizer" / "sidequest-flags.json",
    ]
    if all(path.exists() for path in needed) and _flag_manifest_in_sync(needed[0], needed[2]):
        return
    # NOTE (W4-R2-a carried minor, investigated and REJECTED): scrubbing
    # JWT_SECRET here would break the sidequest consistency test by design —
    # the suite regenerates BOTH the untracked plaintext manifests AND the
    # tracked organizer/sidequest-flags.json under the workspace secret so
    # they stay consistent (the committed file is the packaging-time
    # reference; the workspace copy is generated state and must never be
    # committed — see docs/implementation/REM-002/STATUS.md). The guard
    # against accidental commits is procedural + review, matching baseline.
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "build_marina_challenge.py"), "--flags-only"],
        capture_output=True,
        text=True,
    )
    if (
        proc.returncode != 0
        or not all(path.exists() for path in needed)
        or not _flag_manifest_in_sync(needed[0], needed[2])
    ):
        raise RuntimeError(
            "packaging bootstrap failed: could not generate consistent untracked flag manifests "
            "(python scripts/build_marina_challenge.py --flags-only).\n" + (proc.stderr or proc.stdout)[-1500:]
        )


_ensure_packaging_flag_manifests()


@pytest.fixture(scope="session")
def _test_db():
    """Create and migrate the test database once per session.

    In CI the workflow already creates the database, roles, schemas and applies
    migrations before pytest starts, so the bootstrap here is skipped when
    CI_PREPARED_DB=1. Locally (no such flag) this fixture does the full
    bootstrap via dev_db.sh + migrate.sh so a bare `pytest` just works.
    """
    if os.environ.get("CI_PREPARED_DB") == "1":
        return TEST_DB
    env = {**os.environ, "DB": TEST_DB, "PGUSER": "pgadmin", "PGPASSWORD": ""}
    subprocess.run(["bash", str(REPO_ROOT / "scripts" / "dev_db.sh")], check=True, env=env, capture_output=True)
    subprocess.run(
        ["bash", str(REPO_ROOT / "scripts" / "migrate.sh")],
        check=True,
        env={**env, "DB": TEST_DB},
        capture_output=True,
    )
    return TEST_DB


@pytest.fixture(scope="session")
def _gt_engine(_test_db):
    """Initialize the in-process gt engine once per session (REM-002 Wave 1).

    Replaces the pre-split ambient lazy engine: tests that need GT access
    (worker_drain evaluation, scoring, evaluator handlers, direct gt_session
    use) get it through this explicit, idempotent init with the test DSN —
    the environment never carries the URL.
    """
    from app import db_gt

    db_gt.init_gt_engine(GT_URL, "bughunt-test")
    return db_gt


@pytest.fixture(scope="session")
def _app_engine_lock(_test_db):
    """Lock the SHARED app-schema test engine for the whole session (REM-002
    review M-3).

    The staff app's lifespan now rebinds the app engine with the staff
    pg_stat_activity label (db.init_app_engine — first init wins). In the
    pytest process every fixture shares one engine by design; without this
    lock, entering the staff lifespan would rebind the global engine to the
    admin_api DSN and every LATER test (participant ones included) would
    silently run as admin_api. Pre-binding here makes the lifespan rebind a
    no-op in tests while production staff still gets its own label.
    """
    from app import db

    db.init_app_engine(APP_URL, "bughunt-api")
    return db


@pytest.fixture()
def seeded_db(_test_db, _gt_engine):
    """Reset seed data before every test so tests are order-independent.

    Seeding uses EXPLICIT URL parameters (app/gt/admin) per the Wave 1 seed
    contract — the pytest environment carries none of them.
    """
    from seed import main as seed_main

    seed_main(reset=True, app_url=APP_URL, gt_url=GT_URL, admin_url=ADMIN_URL)
    return TEST_DB


@pytest.fixture()
def _clear_rate_limits():
    """The in-process token buckets must not leak between tests."""
    from app import deps
    from app.workspace import reset_admission_state

    deps._bucket.clear()
    reset_admission_state()
    yield
    deps._bucket.clear()
    reset_admission_state()


class _GatewayDispatch:
    """ASGI gateway stand-in: routes staff-owned requests to the staff app.

    Mirrors the production API gateway (WAVE_PLAN amendment 1): a request is
    sent to the staff app iff its (path template, method) FULL-matches one of
    the staff app's actually registered routes — the dispatch stays correct
    as agent B fills the staff routers, with no hardcoded prefix list to
    drift. Everything else (including OPTIONS preflights, which both apps'
    identical CORS stacks answer before routing) goes to the participant
    app.

    Lifespan: NONE runs in this process (PR final R3, reviewer 3 F-3 —
    corrected from the earlier "staff lifespan runs" claim). The ``client``
    fixture yields the TestClient WITHOUT entering its context manager, so
    starlette never sends ASGI lifespan messages and neither app's startup
    validation (production config, identity pinning, fail-closed isolation
    checks) executes here; the lifespan scope is answered with an immediate
    startup.complete for safety should any future caller enter the context.
    Boot coverage lives in the subprocess tests (test_process_isolation.py)
    and the CI process-isolation job.
    """

    def __init__(self, participant_app, staff_app) -> None:
        self.participant_app = participant_app
        self.staff_app = staff_app

    def _staff_handles(self, scope) -> bool:
        from starlette.routing import Match

        for route in self.staff_app.routes:
            match, _child_scope = route.matches(scope)
            if match is Match.FULL:
                return True
        return False

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            await self._no_lifespan(scope, receive, send)
            return
        target = self.staff_app if self._staff_handles(scope) else self.participant_app
        await target(scope, receive, send)

    async def _no_lifespan(self, scope, receive, send):
        # PR final R3 (reviewer 3 F-3): no app lifespan runs inside the pytest
        # process — neither app's startup validation is safe here (staff/
        # evaluator modules are legitimately loaded for other fixtures, and
        # the DSN identity pins would refuse the shared test DSNs by design).
        # Boot validation is owned by the subprocess tests in
        # test_process_isolation.py and the CI process-isolation job.
        while True:
            message = await receive()
            if message["type"] == "lifespan.startup":
                await send({"type": "lifespan.startup.complete"})
            elif message["type"] == "lifespan.shutdown":
                await send({"type": "lifespan.shutdown.complete"})
                return


@pytest.fixture(scope="session")
def _gateway_app(_gt_engine):
    """Build both apps once and wrap them in the gateway dispatcher."""
    import app.participant_app as participant_app_module
    import app.staff_app as staff_app_module

    return _GatewayDispatch(participant_app_module.app, staff_app_module.app)


@pytest.fixture()
def client(seeded_db, _clear_rate_limits, _gateway_app):
    """Gateway-simulating composite client (replaces the combined app client).

    ``client.app`` is the composite ASGI gateway, so helpers that rebuild a
    TestClient on it (organizer_client / participant_client below) keep
    working and every request is dispatched per the staff route table.
    Yielded WITHOUT entering the TestClient context: no lifespan runs in
    this process (see _GatewayDispatch — PR final R3); boot validation is
    owned by the subprocess isolation tests.
    """
    yield TestClient(_gateway_app)


@pytest.fixture()
def participant_app_client(seeded_db, _clear_rate_limits):
    """Participant-app-only client (REM-002 Wave 1).

    Named ``participant_app_client`` because the long-standing
    ``participant_client(client, email)`` helper below keeps its name (30+
    test files import it). Requests are served by the participant factory
    alone — staff paths 404 here by construction. The participant lifespan
    is intentionally NOT entered in-process (see module docstring); the
    fail-closed startup is proven in subprocesses by
    tests/test_process_isolation.py.
    """
    import app.participant_app as participant_app_module

    yield TestClient(participant_app_module.app)


@pytest.fixture()
def staff_client(seeded_db, _clear_rate_limits, _gt_engine, _app_engine_lock, monkeypatch):
    """Staff-app-only client with a constructor-injected GT URL (never env).

    Entering the TestClient context RUNS the staff lifespan — including the
    app-DSN identity pin (PR final R3) and the GT boot probe (REM-002 review
    M-1; the test GT engine is real, so the probe passes) — so the app DSN is
    first pointed at the bounded admin_api test credential: the process-wide
    DATABASE_URL_APP is the participant app_api DSN, which the staff pin must
    (and does) refuse. The shared app-schema ENGINE itself stays bound to the
    test app_api DSN for the whole session (_app_engine_lock: the lifespan's
    staff-label rebind is a no-op in-process — first init wins); only the
    pin's view of the setting changes. admin_api privilege coverage runs on
    a dedicated engine in tests/test_db_role_grants.py (M-13).
    """
    from app import config
    from app.config_staff import get_staff_settings
    from app.staff_app import create_staff_app

    admin_app_url = (
        f"postgresql+psycopg://admin_api:admin_api_dev@127.0.0.1:{PGPORT}/{TEST_DB}?options=-c%20timezone%3DUTC"
    )
    monkeypatch.setattr(config.settings, "database_url_app", admin_app_url, raising=False)
    staff_app = create_staff_app(get_staff_settings(database_url_gt=GT_URL))
    with TestClient(staff_app) as c:
        yield c


STAFF_PW = "Dev-only!Passw0rd!"


def organizer_client(client: TestClient) -> TestClient:
    """An organizer-authenticated TestClient reusing the given client's app."""
    resp = client.post("/v1/auth/login", json={"email": "organizer@example.com", "password": STAFF_PW})
    assert resp.status_code == 200, resp.text
    org = resp.json()
    oc = TestClient(client.app)
    oc.headers.update({"Authorization": f"Bearer {org['access_token']}"})
    return oc


def login(client, email: str, password: str = STAFF_PW) -> dict:
    r = client.post("/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


def participant_client(client, email: str) -> TestClient:
    """A participant client with rules accepted, on a live event and active stage.

    Idempotent: calling it twice within one test continues from current state
    instead of replaying forbidden transitions.
    """
    org = client.post("/v1/auth/login", json={"email": "organizer@example.com", "password": STAFF_PW}).json()
    oc = TestClient(client.app)
    oc.headers.update({"Authorization": f"Bearer {org['access_token']}"})
    # Admin lifecycle routes (event status / readiness / stage control) are
    # step-up gated (REM-003/005); the shared harness confirms once per
    # organizer session so tests exercise the guarded paths as an operator
    # who has actually confirmed identity.
    oc.post("/v1/auth/step-up", json={"password": STAFF_PW}).raise_for_status()
    event_id = oc.get("/v1/admin/events").json()["events"][0]["id"]
    event_status = oc.get("/v1/admin/events").json()["events"][0]["status"]
    if event_status == "configured":
        oc.post(
            f"/v1/admin/events/{event_id}/status", json={"status": "ready", "reason": "test setup: event to ready"}
        ).raise_for_status()
        for item in oc.get(f"/v1/admin/events/{event_id}/readiness").json()["items"]:
            oc.post(
                f"/v1/admin/events/{event_id}/readiness/{item['key']}",
                json={"state": "checked", "reason": "test setup: readiness checked"},
            )
        oc.post(
            f"/v1/admin/events/{event_id}/status", json={"status": "live", "reason": "test setup: event live"}
        ).raise_for_status()
    stage = oc.get(f"/v1/admin/events/{event_id}/live").json()["stages"][0]
    stage_id = stage["id"]
    # advance the stage to active from wherever it currently is
    for action in ("seal", "arm", "start"):
        if stage["status"] in ("released", "final", "ended", "evaluating"):
            break  # late-stage tests must not rewind state
        r = oc.post(f"/v1/admin/stages/{stage_id}/control", json={"action": action, "reason": "test setup"})
        if r.status_code == 200:
            stage["status"] = {"seal": "sealed", "arm": "armed", "start": "active"}[action]

    token = login(client, email)["access_token"]
    pc = TestClient(client.app)
    pc.headers.update({"Authorization": f"Bearer {token}"})
    me = pc.get("/v1/me").json()
    if not me.get("rules_accepted"):
        pc.post("/v1/me/acceptances", json={}).raise_for_status()
    pc.headers.update({"X-Stage-Id": stage_id})
    pc._stage_id = stage_id  # type: ignore[attr-defined]
    return pc


def worker_drain(n: int = 30) -> int:
    """Run pending jobs synchronously (no worker process needed in tests)."""
    from app import auto_submit, evaluator, evaluator_level  # noqa: F401  (register all handlers)
    from app.jobs import drain

    return drain(max_jobs=n)
