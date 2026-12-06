#!/usr/bin/env python3
"""Provision isolated per-student coding-agent containers on one organizer host.

The Fall Back event is offline at the venue, so the optional Level 3
coding-agent workspace can run as N containers on the organizer's laptop
instead of cloud Codespaces. This script is the organizer-side runner. For
each student it creates

  - its own named volume for the Codex home (chat history, config and the
    student's own credential) and its own named volume for the challenge
    workspace,
  - its own bridge network, so no two student containers share a network,
  - a hard memory cap (swap included), a CPU quota, a PID cap, all Linux
    capabilities dropped and no-new-privileges,
  - no host home, no host socket and no shared volume.

The runner never handles a student credential: each student signs in inside
their own container with their own ChatGPT account. See
docs/LOCAL_AGENT_HOSTING.md for the shared-IP risks and the RAM budget.

Usage:
    docker build -t fallback-agent:latest codespace/
    python3 scripts/run_agent_containers.py start --students 35 \\
        --image fallback-agent:latest --repo /tmp/marina-codespace-a
    python3 scripts/run_agent_containers.py status --students 35
    python3 scripts/run_agent_containers.py stop --students 35          # keeps volumes
    python3 scripts/run_agent_containers.py stop --students 35 --purge  # deletes them
    python3 scripts/run_agent_containers.py budget --students 35 --memory 640m

Access: this script provisions the containers; how a student reaches one
(docker exec for organizer-supervised use, or a terminal/SSH service the
organizer provides) is an organizer decision documented in
docs/LOCAL_AGENT_HOSTING.md. The script publishes no host ports by default.
"""

from __future__ import annotations

import argparse
import shlex
import subprocess
import sys
from pathlib import Path

PREFIX = "fallback-agent"
CODEX_HOME = "/home/node/.codex"
WORKSPACE = "/workspaces/marina"
MAX_STUDENTS = 64
MAX_PORT_INDEX = 40000
DEFAULT_HOST_TOTAL = "32g"
DEFAULT_HOST_RESERVE = "6g"


def student_slug(index: int) -> str:
    return f"{index:02d}"


def container_name(index: int) -> str:
    return f"{PREFIX}-{student_slug(index)}"


def codex_volume(index: int) -> str:
    return f"{PREFIX}-{student_slug(index)}-codex"


def workspace_volume(index: int) -> str:
    return f"{PREFIX}-{student_slug(index)}-workspace"


def network_name(index: int) -> str:
    return f"{PREFIX}-net-{student_slug(index)}"


def parse_students(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an integer: {value!r}") from None
    if not 1 <= number <= MAX_STUDENTS:
        raise argparse.ArgumentTypeError(f"students must be between 1 and {MAX_STUDENTS}")
    return number


def memory_bytes(spec: str) -> int:
    """Parse a Docker memory size such as 640m, 1g or 524288000 into bytes."""
    text = spec.strip().lower()
    units = {"k": 1024, "m": 1024**2, "g": 1024**3}
    if text and text[-1] in units:
        number, unit = text[:-1], text[-1]
    else:
        number, unit = text, ""
    try:
        value = float(number)
    except ValueError:
        raise ValueError(f"invalid memory size: {spec!r}") from None
    if value <= 0:
        raise ValueError(f"memory size must be positive: {spec!r}")
    return int(value * units.get(unit, 1))


def build_network_create_args(index: int) -> list[str]:
    # One bridge network per student, with inter-container communication off:
    # even a second container attached later has no L2/L3 path to another
    # student's container.
    return [
        "network",
        "create",
        "--driver",
        "bridge",
        "-o",
        "com.docker.network.bridge.enable_icc=false",
        network_name(index),
    ]


def build_run_args(
    index: int,
    image: str,
    memory: str,
    cpus: str,
    pids_limit: int,
    port_base: int | None = None,
    bind_address: str = "127.0.0.1",
) -> list[str]:
    """Docker arguments for one student container.

    The isolation invariants are asserted by scripts/tests/test_agent_containers.py:
    only the two per-student named volumes are mounted, and there is no host
    home, no Docker socket, no host network and no shared IPC/PID namespace.
    """
    args = [
        "run",
        "-d",
        "--name",
        container_name(index),
        "--hostname",
        f"agent-{student_slug(index)}",
        "--label",
        f"fallback.agent.student={student_slug(index)}",
        "--memory",
        memory,
        "--memory-swap",
        memory,
        "--cpus",
        cpus,
        "--pids-limit",
        str(pids_limit),
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--network",
        network_name(index),
        "-e",
        f"CODEX_HOME={CODEX_HOME}",
        "-e",
        f"AGENT_STUDENT={student_slug(index)}",
        "-v",
        f"{codex_volume(index)}:{CODEX_HOME}",
        "-v",
        f"{workspace_volume(index)}:{WORKSPACE}",
        "-w",
        WORKSPACE,
    ]
    if port_base is not None:
        if port_base + index - 1 > MAX_PORT_INDEX:
            raise ValueError(f"port for student {index} exceeds {MAX_PORT_INDEX}")
        args += ["-p", f"{bind_address}:{port_base + index - 1}:4173"]
    args += [image, "sleep", "infinity"]
    return args


def budget(
    students: int,
    memory: str,
    host_total: str = DEFAULT_HOST_TOTAL,
    host_reserve: str = DEFAULT_HOST_RESERVE,
) -> dict[str, int | bool]:
    """Worst-case container ceiling plus the host reserve against total RAM."""
    per_container = memory_bytes(memory)
    containers = students * per_container
    reserve = memory_bytes(host_reserve)
    total = memory_bytes(host_total)
    return {
        "per_container": per_container,
        "containers": containers,
        "host_reserve": reserve,
        "host_total": total,
        "committed": containers + reserve,
        "headroom": total - containers - reserve,
        "fits": containers + reserve <= total,
    }


def _docker(cmd: list[str]) -> list[str]:
    return ["docker", *cmd]


def _run(cmd: list[str], dry_run: bool = False) -> int:
    full = _docker(cmd)
    if dry_run:
        print("+ " + " ".join(shlex.quote(part) for part in full))
        return 0
    return subprocess.run(full, check=False).returncode


def _exists(cmd: list[str]) -> bool:
    return subprocess.run(_docker(cmd), check=False, capture_output=True).returncode == 0


def _volume_is_empty(index: int, image: str) -> bool:
    probe = [
        "run",
        "--rm",
        "-v",
        f"{workspace_volume(index)}:{WORKSPACE}",
        image,
        "bash",
        "-lc",
        f'test -z "$(ls -A {WORKSPACE})"',
    ]
    return _exists(probe)


def start(args: argparse.Namespace) -> int:
    repo = args.repo.resolve()
    if not (repo / ".devcontainer" / "post-create.sh").is_file():
        print(f"error: {repo} is not an assembled workspace (no .devcontainer/post-create.sh)", file=sys.stderr)
        return 2
    if not args.dry_run and not _exists(["image", "inspect", args.image]):
        print(f"error: image {args.image!r} not found; run: docker build -t {args.image} codespace/", file=sys.stderr)
        return 2
    for index in range(1, args.students + 1):
        name = container_name(index)
        run_args = build_run_args(
            index,
            args.image,
            args.memory,
            args.cpus,
            args.pids_limit,
            args.port_base,
            args.bind_address,
        )
        if args.dry_run:
            _run(["volume", "create", codex_volume(index)], True)
            _run(["volume", "create", workspace_volume(index)], True)
            _run(build_network_create_args(index), True)
            _run(run_args, True)
            _run(["cp", f"{repo}/.", f"{name}:{WORKSPACE}"], True)
            if args.bootstrap:
                _run(["exec", name, "bash", "-lc", f"cd {WORKSPACE} && bash .devcontainer/post-create.sh"], True)
            print(f"{name}: ready (dry run)")
            continue
        if _exists(["container", "inspect", name]):
            print(f"{name}: already exists, left untouched")
            continue
        if not _exists(["volume", "inspect", codex_volume(index)]):
            _run(["volume", "create", codex_volume(index)])
        if not _exists(["volume", "inspect", workspace_volume(index)]):
            _run(["volume", "create", workspace_volume(index)])
        if not _exists(["network", "inspect", network_name(index)]):
            _run(build_network_create_args(index))
        if _run(run_args) != 0:
            print(f"{name}: docker run failed", file=sys.stderr)
            return 1
        if _volume_is_empty(index, args.image):
            copy_status = _run(["cp", f"{repo}/.", f"{name}:{WORKSPACE}"])
            if copy_status != 0:
                print(f"{name}: workspace copy failed", file=sys.stderr)
                return 1
        if args.bootstrap:
            bootstrap_status = _run(
                ["exec", name, "bash", "-lc", f"cd {WORKSPACE} && bash .devcontainer/post-create.sh"]
            )
            if bootstrap_status != 0:
                print(f"{name}: post-create failed; run it manually in the container", file=sys.stderr)
                return 1
        print(f"{name}: ready")
    return 0


def stop(args: argparse.Namespace) -> int:
    for index in range(1, args.students + 1):
        name = container_name(index)
        if args.dry_run:
            _run(["rm", "-f", name], True)
            _run(["network", "rm", network_name(index)], True)
            if args.purge:
                for volume in (codex_volume(index), workspace_volume(index)):
                    _run(["volume", "rm", volume], True)
            print(f"{name}: stopped (dry run)")
            continue
        if _exists(["container", "inspect", name]):
            _run(["rm", "-f", name])
        if _exists(["network", "inspect", network_name(index)]):
            _run(["network", "rm", network_name(index)])
        if args.purge:
            for volume in (codex_volume(index), workspace_volume(index)):
                if _exists(["volume", "inspect", volume]):
                    _run(["volume", "rm", volume])
        print(f"{name}: stopped" + (" and purged" if args.purge else " (volumes kept)"))
    return 0


def status(args: argparse.Namespace) -> int:
    shown = subprocess.run(
        [
            "docker",
            "ps",
            "-a",
            "--filter",
            "label=fallback.agent.student",
            "--format",
            "table {{.Names}}\t{{.Status}}\t{{.Image}}",
        ],
        check=False,
    ).returncode
    if shown != 0:
        return shown
    running = subprocess.run(
        ["docker", "ps", "-q", "--filter", "label=fallback.agent.student"],
        check=False,
        capture_output=True,
        text=True,
    ).stdout.split()
    if running:
        subprocess.run(
            ["docker", "stats", "--no-stream", "--format", "table {{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}", *running],
            check=False,
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    start_p = sub.add_parser("start", help="create and start per-student containers")
    start_p.add_argument("--students", type=parse_students, required=True)
    start_p.add_argument("--image", default="fallback-agent:latest")
    start_p.add_argument("--repo", type=Path, required=True, help="assembled workspace repository")
    start_p.add_argument("--memory", default="640m", help="per-container memory cap (swap included)")
    start_p.add_argument("--cpus", default="1", help="per-container CPU quota")
    start_p.add_argument("--pids-limit", type=int, default=512)
    start_p.add_argument(
        "--port-base",
        type=int,
        default=None,
        help="optional host port for the app of student 1 (student N gets base+N-1)",
    )
    start_p.add_argument("--bind-address", default="127.0.0.1")
    start_p.add_argument("--bootstrap", action="store_true", help="run .devcontainer/post-create.sh in each container")
    start_p.add_argument("--dry-run", action="store_true", help="print docker commands without running them")
    start_p.set_defaults(func=start)

    stop_p = sub.add_parser("stop", help="stop and remove containers (volumes are kept unless --purge)")
    stop_p.add_argument("--students", type=parse_students, required=True)
    stop_p.add_argument(
        "--purge", action="store_true", help="also delete the per-student volumes (credentials and chats)"
    )
    stop_p.add_argument("--dry-run", action="store_true")
    stop_p.set_defaults(func=stop)

    status_p = sub.add_parser("status", help="show the agent containers and their live memory use")
    status_p.add_argument("--students", type=parse_students, required=True)
    status_p.set_defaults(func=status)

    budget_p = sub.add_parser("budget", help="check the worst-case RAM budget for N containers")
    budget_p.add_argument("--students", type=parse_students, default=35)
    budget_p.add_argument("--memory", default="640m")
    budget_p.add_argument("--host-total", default=DEFAULT_HOST_TOTAL)
    budget_p.add_argument("--host-reserve", default=DEFAULT_HOST_RESERVE)
    budget_p.set_defaults(func=print_budget)

    args = parser.parse_args(argv)
    if getattr(args, "memory", None) is not None:
        try:
            memory_bytes(args.memory)
        except ValueError as exc:
            parser.error(str(exc))
    return args.func(args)


def print_budget(args: argparse.Namespace) -> int:
    result = budget(args.students, args.memory, args.host_total, args.host_reserve)
    mib = 1024**2
    print(f"containers: {args.students} x {args.memory} cap = {result['containers'] / mib:.1f} MiB")
    print(f"host reserve (OS + organizer apps): {result['host_reserve'] / mib:.1f} MiB")
    print(f"committed worst case: {result['committed'] / mib:.1f} MiB of {result['host_total'] / mib:.1f} MiB")
    print(f"headroom: {result['headroom'] / mib:.1f} MiB")
    print("fits" if result["fits"] else "DOES NOT FIT: lower --memory or --students")
    return 0 if result["fits"] else 1


if __name__ == "__main__":
    sys.exit(main())
