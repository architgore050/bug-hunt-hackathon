"""Organizer-side hidden test for P2-13 (BUG-25). Generated artifact.

Gate: fails on the injected build, passes on the repaired reference build.
"""

import os
import sys
from pathlib import Path

APP_ROOT = Path(os.environ["APP_ROOT"]).resolve()
os.environ["MARINA_DB"] = ":memory:"
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

# Mirror the tree's test/conftest.py import-time setup, widened to the whole
# stdlib http family: pytest has already imported http.client etc. from the
# stdlib package, and the challenge's http package (which extends its path to
# the stdlib one) must win every later `import http.*` with a clean parent.
for _name in [k for k in sys.modules if k == "http" or k.startswith("http.")]:
    del sys.modules[_name]
import test.conftest  # noqa: F401  (import-time setup, no fixtures needed)

from test.helpers.db import open_db
from test.helpers.http import cookie_max_age, register_user, start_app


def test_tc_p2_13() -> None:
    app = start_app()
    try:
        account = register_user(app)
        db = open_db()
        db.execute(
            "UPDATE sessions SET expires_at = ? WHERE user_id = ?",
            ("2020-01-01T00:00:00.000Z", account["user"]["id"]),
        )
        expired = app.call("GET", "/api/auth/me", cookie=account["cookie"])
        assert expired.status == 401, "an expired session must be rejected"
        left = db.execute(
            "SELECT count(*) AS n FROM sessions WHERE user_id = ?", (account["user"]["id"],)
        ).fetchone()["n"]
        assert left == 0, "the expired row is purged on the failed lookup"
        live = app.call("POST", "/api/auth/login", body={"email": account["email"], "password": "correct-horse-1"})
        assert live.status == 200, "a fresh login still works"
    finally:
        app.close()
