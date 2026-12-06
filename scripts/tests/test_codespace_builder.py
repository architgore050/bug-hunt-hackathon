"""Offline tests for scripts/build_codespace_repo.py (no Codespace, no network).

Run directly: python scripts/tests/test_codespace_builder.py
Not collected by pytest (scripts/ is outside the test path), mirroring
scripts/tests/test_drain_logic.py and test_run_dev_health.sh; ci.yml's
source-hygiene job executes it from the repo root.

The tests build the real Option A and Option B participant repositories into
temporary directories and assert the harness layout, the stripped agent/
directory, the leakage-lint guard, the rebuild marker, and the refusal paths
(output inside the repository, foreign non-empty output, path escape). They
never touch the repository tree.
"""

import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parent.parent.parent
SCRIPT = REPO / "scripts" / "build_codespace_repo.py"


def load_builder():
    spec = importlib.util.spec_from_file_location("build_codespace_repo", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_builder(*args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=REPO,
        capture_output=True,
        text=True,
    )


class CodespaceBuilderTest(unittest.TestCase):
    def assert_built_tree(self, out: pathlib.Path) -> None:
        devcontainer = out / ".devcontainer"
        self.assertTrue((devcontainer / "devcontainer.json").is_file())
        self.assertTrue((devcontainer / "Dockerfile").is_file())
        post_create = devcontainer / "post-create.sh"
        self.assertTrue(post_create.is_file())
        self.assertTrue(post_create.stat().st_mode & 0o111, "post-create.sh must be executable")
        self.assertTrue((devcontainer / "welcome.txt").is_file())
        for script in ("agent-entrypoint.sh", "agent-run.sh"):
            self.assertTrue((devcontainer / script).is_file())
            self.assertTrue((devcontainer / script).stat().st_mode & 0o111, f"{script} must be executable")
        self.assertTrue((out / "CODESPACE.md").is_file())
        start_app = out / "start-app.sh"
        self.assertTrue(start_app.is_file())
        self.assertTrue(start_app.stat().st_mode & 0o111, "start-app.sh must be executable")
        self.assertTrue((out / ".gitignore").is_file())
        self.assertTrue((out / ".codespace-build-marker").is_file())
        self.assertFalse((out / "agent").exists(), "the agent/ brief must never ship")
        # The devcontainer JSON is valid and wired to the copied script.
        config = json.loads((devcontainer / "devcontainer.json").read_text(encoding="utf-8"))
        self.assertEqual(config["postCreateCommand"], "bash .devcontainer/post-create.sh")
        self.assertEqual(config["build"]["dockerfile"], "Dockerfile")

    def test_builds_both_options(self):
        for option in ("a", "b"):
            with self.subTest(option=option), tempfile.TemporaryDirectory() as tmp:
                out = pathlib.Path(tmp) / "repo"
                result = run_builder("--option", option, "--out", str(out))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("leakage lint: passed", result.stdout)
                self.assert_built_tree(out)

    def test_rebuild_over_marked_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "repo"
            first = run_builder("--option", "a", "--out", str(out))
            self.assertEqual(first.returncode, 0, first.stderr)
            second = run_builder("--option", "a", "--out", str(out))
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assert_built_tree(out)

    def test_refuses_foreign_nonempty_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "user-data"
            out.mkdir()
            keep = out / "important.txt"
            keep.write_text("do not delete me", encoding="utf-8")
            result = run_builder("--option", "a", "--out", str(out))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("was not built here", result.stderr)
            self.assertEqual(keep.read_text(encoding="utf-8"), "do not delete me")

    def test_refuses_output_inside_repository(self):
        import os

        out = REPO / f"tmp-codespace-out-{os.getpid()}"
        result = run_builder("--option", "a", "--out", str(out))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("outside the repository tree", result.stderr)
        self.assertFalse(out.exists())

    def test_participant_path_escape_rejected(self):
        builder = load_builder()
        with tempfile.TemporaryDirectory() as tmp:
            tree = pathlib.Path(tmp) / "tree"
            tree.mkdir()
            (tree / "app.js").write_text("ok", encoding="utf-8")
            (pathlib.Path(tmp) / "outside.txt").write_text("secret", encoding="utf-8")
            out = pathlib.Path(tmp) / "out"
            out.mkdir()
            for bad in ("../outside.txt", str(pathlib.Path(tmp) / "outside.txt")):
                with self.subTest(path=bad), self.assertRaises(SystemExit):
                    builder.copy_participant_tree(tree, [bad], out)
            self.assertFalse((out / "outside.txt").exists())

    def test_refuses_to_overwrite_participant_gitignore(self):
        builder = load_builder()
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp)
            keep = out / ".gitignore"
            keep.write_text("participant", encoding="utf-8")
            with self.assertRaises(SystemExit):
                builder.copy_harness(out)
            self.assertEqual(keep.read_text(encoding="utf-8"), "participant")

    def test_leakage_lint_rejects_planted_token(self):
        builder = load_builder()
        manifest = REPO / "organizer" / "injection-manifest.json"
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "repo"
            result = run_builder("--option", "a", "--out", str(out))
            self.assertEqual(result.returncode, 0, result.stderr)
            (out / "LEAK.txt").write_text("FLAG{planted}", encoding="utf-8")
            with self.assertRaises(SystemExit):
                builder.run_leakage_lint(out, manifest)


if __name__ == "__main__":
    unittest.main()
