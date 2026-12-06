"""Organizer-side hidden test for P2-12 (BUG-24). Generated artifact.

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


def test_tc_p2_12() -> None:
    app = start_app()
    try:
        all_notes = app.call("GET", "/api/notes?limit=100")
        ordered_ids = [note["id"] for note in all_notes.body["notes"]]
        first = app.call("GET", "/api/notes?limit=5&page=1")
        second = app.call("GET", "/api/notes?limit=5&page=2")
        assert first.body["page"]["offset"] == 0
        assert second.body["page"]["offset"] == 5, "the offset follows the requested page size"
        assert [note["id"] for note in second.body["notes"]] == ordered_ids[5:10], "page two is the next slice"
        seen = [note["id"] for note in first.body["notes"]] + [note["id"] for note in second.body["notes"]]
        assert len(set(seen)) == 10, "no overlap and no gap"
    finally:
        app.close()
