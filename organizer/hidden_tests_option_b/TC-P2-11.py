"""Organizer-side hidden test for P2-11 (BUG-23). Generated artifact.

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


def test_tc_p2_11() -> None:
    app = start_app()
    try:
        owner = register_user(app)
        other = register_user(app)
        created = app.call(
            "POST", "/api/notes", cookie=owner["cookie"], body={"title": "Owner target", "body": "body", "subject": "systems"}
        )
        note_id = created.body["note"]["id"]
        comment = app.call("POST", "/api/comments", cookie=owner["cookie"], body={"note_id": note_id, "body": "mine"})
        assert comment.status == 201
        hijack = app.call(
            "PUT", f"/api/comments/{comment.body['comment']['id']}", cookie=other["cookie"], body={"body": "hijacked"}
        )
        assert hijack.status == 404, "a non-owner cannot edit a comment"
        hijack_delete = app.call("DELETE", f"/api/comments/{comment.body['comment']['id']}", cookie=other["cookie"])
        assert hijack_delete.status == 404, "a non-owner cannot delete a comment"
        listing = app.call("GET", f"/api/comments/{note_id}")
        assert len(listing.body["comments"]) == 1, "the comment survives"
        assert listing.body["comments"][0]["body"] == "mine", "the body is unchanged"
        own = app.call("PUT", f"/api/comments/{comment.body['comment']['id']}", cookie=owner["cookie"], body={"body": "edited"})
        assert own.status == 200, "the owner can still edit"
    finally:
        app.close()
