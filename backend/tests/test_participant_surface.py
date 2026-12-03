"""Participant-app HTTP surface coverage (PR final R3, reviewer 3 F-4).

The gateway-simulating ``client`` fixture dispatches every request that
FULL-matches a staff route to the STAFF app — including the dual-mounted
``auth``/``me`` families — so the participant app's own copies of those
handlers received zero functional coverage anywhere in the pytest suite
(only route-shape pinning and the backend-e2e journey touched them). This
module wires the previously-unused ``participant_app_client`` fixture: the
dual-mount families are exercised end-to-end on the participant factory
alone, and the staff families plus the two PR-final-R3 relocated routes
(admin-only register, organizer step-up official-run-signature) are proven
404-by-construction on the public surface.
"""

from conftest import STAFF_PW


def test_health_is_served_by_the_participant_app(participant_app_client):
    """The public liveness probe answers on the participant factory itself."""
    response = participant_app_client.get("/health")
    assert response.status_code == 200, response.text
    assert "worker" not in response.json()  # no staff detail branch (W1)


def test_dual_mount_auth_family_works_on_the_participant_app(participant_app_client):
    """login -> me -> refresh run end-to-end on the participant app's OWN
    auth router (decision 8: staff log in on their own origin; participants
    on theirs — both copies must actually work)."""
    login = participant_app_client.post("/v1/auth/login", json={"email": "organizer@example.com", "password": STAFF_PW})
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]

    me = participant_app_client.get("/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200, me.text
    assert me.json()["email"] == "organizer@example.com"

    sessions = participant_app_client.get("/v1/me/sessions", headers={"Authorization": f"Bearer {token}"})
    assert sessions.status_code == 200, sessions.text

    refresh = participant_app_client.post("/v1/auth/refresh")
    # 200 (valid cookie), 401 (no cookie) or 403 (origin gate: the TestClient
    # origin is not in FRONTEND_ORIGIN) — any of the three proves the
    # participant app's own refresh handler executed; 404 would mean the
    # route is missing from the public surface.
    assert refresh.status_code in (200, 401, 403), refresh.text


def test_staff_families_404_by_construction_on_the_participant_app(participant_app_client):
    """Spec §4.3: staff paths 404 (never 401/403) on the public surface —
    including the two routes PR final R3 relocated to the staff app."""
    token = participant_app_client.post(
        "/v1/auth/login", json={"email": "organizer@example.com", "password": STAFF_PW}
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    staff_get_paths = (
        "/v1/admin/events",
        "/v1/admin/challenges/00000000-0000-0000-0000-000000000000/ground-truth/flags",
        "/v1/review/queue",
        "/v1/ops/flags",
        "/v1/testing/health",
        "/v1/admin/execution/health",
    )
    for path in staff_get_paths:
        unauth = participant_app_client.get(path)
        assert unauth.status_code == 404, (path, "unauthenticated", unauth.status_code)
        authed = participant_app_client.get(path, headers=headers)
        assert authed.status_code == 404, (path, "authenticated organizer", authed.status_code)

    # The relocated routes: even an authenticated ORGANIZER gets 404 on the
    # public origin — the handler does not exist there (it must not 401/403,
    # which would leak that the route exists).
    staff_post_paths = (
        "/v1/execution/jobs/00000000-0000-0000-0000-000000000000/cancel",
        "/v1/execution/submissions/00000000-0000-0000-0000-000000000000/official-run-signature",
        "/v1/auth/register",
    )
    for path in staff_post_paths:
        unauth = participant_app_client.post(path, json={})
        assert unauth.status_code == 404, (path, "unauthenticated", unauth.status_code)
        authed = participant_app_client.post(path, json={}, headers=headers)
        assert authed.status_code == 404, (path, "authenticated organizer", authed.status_code)


def test_staff_client_serves_staff_families_on_the_staff_app(staff_client):
    """PR final R3 round-2 (verifier B F-6): the staff_client fixture — which
    enters the staff lifespan (production-config validation, the admin_api
    app-DSN identity pin, gt_author GT init) — serves the staff families the
    participant surface 404s, proving the relocated routes live on the staff
    factory end-to-end (not just in the route inventories)."""
    login = staff_client.post("/v1/auth/login", json={"email": "organizer@example.com", "password": STAFF_PW})
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # The staff detail health branch exists ONLY on the staff app (it is
    # staff-token gated: 401 without, 200 with).
    detail_unauth = staff_client.get("/health?detail=full")
    assert detail_unauth.status_code == 401, detail_unauth.text
    detail = staff_client.get("/health?detail=full", headers=headers)
    assert detail.status_code == 200, detail.text

    # The relocated routes exist on the staff factory: register is reachable
    # (organizer without step-up gets the step-up gate's 403, NOT a 404) and
    # the official-run-signature path is routed (401/403/422-family, not 404).
    register = staff_client.post("/v1/auth/register", json={}, headers=headers)
    assert register.status_code != 404, register.text
    signature = staff_client.post(
        "/v1/execution/submissions/00000000-0000-0000-0000-000000000000/official-run-signature",
        json={},
        headers=headers,
    )
    assert signature.status_code != 404, signature.text

    # A staff-only family sample.
    events = staff_client.get("/v1/admin/events", headers=headers)
    assert events.status_code == 200, events.text
