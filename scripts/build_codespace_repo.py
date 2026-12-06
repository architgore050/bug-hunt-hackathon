#!/usr/bin/env python3
"""Assemble a publishable participant Codespace repository (OPTIONAL path).

This script builds the repository a team opens in GitHub Codespaces for the
optional Level 3 coding-agent path. It combines:

  - the participant file set of one challenge option (from that tree's
    PARTICIPANT_FILES.json, which never contains organizer material), and
  - the Codespace harness under ``codespace/`` (devcontainer, Dockerfile,
    post-create, welcome, participant guide).

The output is a clean tree that bakes in NO secret and NO organizer material.
Before writing, the same leakage lint used by the challenge build runs over the
assembled tree, so a restricted token can never reach a participant Codespace.

Usage:
    python scripts/build_codespace_repo.py --option a --out /tmp/marina-codespace-a
    python scripts/build_codespace_repo.py --option b --out /tmp/marina-codespace-b

The output directory is a normal repository root: commit it, push it to your
team's GitHub repository, then open it with Code > Codespaces.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CODESPACE = REPO / "codespace"
OPTION_TREES = {
    "a": REPO / "challenge-app",
    "b": REPO / "challenge-app-option-b",
}

# Files under codespace/ that become the .devcontainer/ harness plus the guide.
# The devcontainer.json, Dockerfile, post-create.sh, welcome.txt and the agent
# session scripts are copied into .devcontainer/ (the Dockerfile builds from
# that context); the participant guide and the app launcher are copied to the
# repository root.
DEVCONTAINER_FILES = [
    "devcontainer.json",
    "Dockerfile",
    "post-create.sh",
    "welcome.txt",
    "agent-entrypoint.sh",
    "agent-run.sh",
]
GUIDE_FILE = "PARTICIPANT_GUIDE.md"
START_APP_FILE = "start-app.sh"
GITIGNORE_FILE = ".gitignore"

# Written into a fresh output directory; its presence marks a previously
# assembled Codespace repo that is safe to rebuild over. A non-empty output
# directory WITHOUT this marker is never removed.
BUILD_MARKER = ".codespace-build-marker"


def fail(msg: str) -> None:
    print(f"BUILD FAILED: {msg}", file=sys.stderr)
    sys.exit(1)


def load_participant_files(tree: Path) -> list[str]:
    manifest = tree / "PARTICIPANT_FILES.json"
    if not manifest.exists():
        fail(f"{tree.name}/PARTICIPANT_FILES.json is missing; generate it from the real tree first")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    files = data.get("files")
    if not isinstance(files, list) or not files:
        fail(f"{manifest} has an unexpected shape")
    # The agent/ materials are Level 3 workspace brief content delivered through
    # the level-gated brief, never as a participant-tree directory (the leakage
    # lint bans an `agent` directory outright). The Codespace guide carries the
    # same rules, so the harness omits them here.
    return [f for f in files if not f.startswith("agent/")]


def copy_participant_tree(tree: Path, files: list[str], out: Path) -> None:
    tree_root = tree.resolve()
    out_root = out.resolve()
    for rel in files:
        # The manifest is a trusted generated artifact, but validate anyway:
        # never copy from outside the option tree or write outside the output.
        src = (tree / rel).resolve()
        if not (src == tree_root or tree_root in src.parents):
            fail(f"participant path escapes the option tree: {rel}")
        dst = (out / rel).resolve()
        if not (dst == out_root or out_root in dst.parents):
            fail(f"participant path escapes the output directory: {rel}")
        if not src.exists():
            fail(f"participant file listed but missing in {tree.name}: {rel}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def copy_harness(out: Path) -> None:
    devcontainer = out / ".devcontainer"
    devcontainer.mkdir(parents=True, exist_ok=True)
    for name in DEVCONTAINER_FILES:
        src = CODESPACE / name
        if not src.exists():
            fail(f"codespace harness file missing: {name}")
        shutil.copy2(src, devcontainer / name)
    # The post-create script must be executable.
    (devcontainer / "post-create.sh").chmod(0o755)
    for name in ("agent-entrypoint.sh", "agent-run.sh"):
        (devcontainer / name).chmod(0o755)
    guide_src = CODESPACE / GUIDE_FILE
    if not guide_src.exists():
        fail(f"codespace guide missing: {GUIDE_FILE}")
    shutil.copy2(guide_src, out / "CODESPACE.md")
    start_app_src = CODESPACE / START_APP_FILE
    if not start_app_src.exists():
        fail(f"codespace app launcher missing: {START_APP_FILE}")
    shutil.copy2(start_app_src, out / START_APP_FILE)
    (out / START_APP_FILE).chmod(0o755)
    # Ignore dependency, runtime, agent-log and credential artifacts so nothing
    # secret or noisy is committed; credentials live under $CODEX_HOME anyway.
    # Never silently replace a file that came from the participant tree.
    gitignore_src = CODESPACE / GITIGNORE_FILE
    if not gitignore_src.exists():
        fail(f"codespace gitignore missing: {GITIGNORE_FILE}")
    gitignore_dst = out / ".gitignore"
    if gitignore_dst.exists():
        fail(".gitignore already exists in the assembled tree; refusing to overwrite it")
    shutil.copy2(gitignore_src, gitignore_dst)


def run_leakage_lint(out: Path, manifest_path: Path) -> None:
    """Reuse the challenge build's leakage lint over the assembled tree.

    The lint fails on organizer tokens (BUG-, FLAG{, answer key, ground truth,
    root cause, and the restricted prose windows) and on banned organizer
    filenames. Running it here guarantees the Codespace repo cannot ship
    restricted material, exactly as the injected challenge tree is guarded.
    """
    # Import works both when this file is run directly (scripts/ is sys.path[0])
    # and when it is imported by a test from another directory.
    scripts_dir = str(Path(__file__).resolve().parent)
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import build_marina_challenge as bmc

    bmc.leakage_lint(out, manifest_path)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--option", choices=["a", "b"], required=True, help="which challenge option to package")
    parser.add_argument("--out", required=True, help="output repository root (created fresh)")
    args = parser.parse_args()

    tree = OPTION_TREES[args.option]
    if not tree.exists():
        fail(f"challenge tree missing: {tree}")
    manifest_path = (
        REPO / "organizer" / ("injection-manifest.json" if args.option == "a" else "injection-manifest-option-b.json")
    )
    if not manifest_path.exists():
        fail(f"injection manifest missing: {manifest_path} (run the challenge build first)")

    out = Path(args.out).resolve()
    if out == REPO or REPO in out.parents:
        fail("output directory must be outside the repository tree")
    if out.exists():
        if not out.is_dir():
            fail(f"output path exists and is not a directory: {out}")
        entries = list(out.iterdir())
        # Rebuild only a previously assembled output (marker present) or an
        # empty directory; NEVER rmtree an arbitrary user directory.
        if entries and (out / BUILD_MARKER) not in entries:
            fail(f"output directory is not empty and was not built here: {out}")
        shutil.rmtree(out)
    out.mkdir(parents=True)
    (out / BUILD_MARKER).write_text("assembled by scripts/build_codespace_repo.py\n", encoding="utf-8")

    files = load_participant_files(tree)
    copy_participant_tree(tree, files, out)
    copy_harness(out)
    run_leakage_lint(out, manifest_path)

    print(f"codespace repo ready: {out}")
    print(f"  option: {args.option} ({tree.name})")
    print(f"  participant files: {len(files)}")
    print(f"  harness: .devcontainer/ + CODESPACE.md + {START_APP_FILE}")
    print("  leakage lint: passed (no organizer material)")
    print("next: git init && git add -A && git commit && git push, then open in Codespaces")


if __name__ == "__main__":
    main()
