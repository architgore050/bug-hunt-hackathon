#!/usr/bin/env python3
"""Provision isolated per-student app-hosting containers on one organizer host.

The Fall Back event is offline at the venue, so the challenge app can run as N
containers on the organizer's laptop instead of cloud Codespaces. Each student
container serves the Marina app (Option A on 4172, Option B on 4174 inside the
container, bound to 0.0.0.0) on UNIQUE host ports, so many students can open
their own app at the same time. This script is the organizer-side runner. For
each student it creates

  - its own named volume for the challenge workspace (plus Codex/Gemini home
    volumes, kept for the optional coding-agent IDE),
  - its own bridge network, so no two student containers share a network,
  - a hard memory cap (swap included), a CPU quota, a PID cap, all Linux
    capabilities dropped and no-new-privileges,
  - no host home, no host socket and no shared volume.

The coding-agent IDE is OFF by default (AGENT_HOSTING_ENABLED=0): the
container hosts the app for the student to try, and the tmux agent session is
only created with --agents. The runner never handles a student credential:
each student signs in inside their own container with their own account. See
docs/LOCAL_AGENT_HOSTING.md for the shared-IP risks and the RAM budget.

Usage:
    docker build -t fallback-agent:latest codespace/
    python3 scripts/run_agent_containers.py start --students 35 \\
        --image fallback-agent:latest --repo /tmp/marina-codespace-a
    python3 scripts/run_agent_containers.py status --students 35
    python3 scripts/run_agent_containers.py stop --students 35          # keeps volumes
    python3 scripts/run_agent_containers.py stop --students 35 --purge  # deletes them
    python3 scripts/run_agent_containers.py budget --students 35 --memory 640m

Access: every student gets unique host ports for both challenge options
(Option A 4172 and Option B 4174, the listeners start-app.sh starts; bases
4200 and 8200 by default), bound to all
interfaces so a student can open the app from their own laptop over the LAN.
The printed student link auto-detects the organizer host's LAN IP (override
with --public-host) and also prints the localhost URL for the organizer's own
browser. `--no-ports` disables the mapping. Nothing in the container may open
a browser on the organizer host: URLs are printed for the student to open on
their own device. See docs/LOCAL_AGENT_HOSTING.md.
"""

from __future__ import annotations

import argparse
import shlex
import socket
import subprocess
import sys
from pathlib import Path

PREFIX = "fallback-agent"
CODEX_HOME = "/home/node/.codex"
WORKSPACE = "/workspaces/marina"
APP_A_PORT = 4172
APP_B_PORT = 4174
DEFAULT_PORT_A_BASE = 4200
DEFAULT_PORT_B_BASE = 8200
MAX_STUDENTS = 64
MAX_PORT = 65535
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


def gemini_volume(index: int) -> str:
    return f"{PREFIX}-{student_slug(index)}-gemini"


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


def host_port(base: int, index: int) -> int:
    return base + index - 1


def detect_lan_ip() -> str | None:
    """Best-effort LAN address students should use to reach this host.

    A UDP socket connect to a documentation-only address (TEST-NET-1) sends
    no packet; the kernel just selects the outbound interface, so the result
    is the host's LAN IP without any network traffic. Falls back to hostname
    resolution, then None (the caller prints a placeholder).
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("192.0.2.1", 9))
        ip = sock.getsockname()[0]
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    finally:
        sock.close()
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    return None


def student_urls(
    index: int,
    port_a_base: int | None,
    port_b_base: int | None,
    public_host: str | None = None,
) -> dict[str, dict]:
    """Per-option URLs for one student: the student browser link and localhost.

    ``public_host`` overrides the auto-detected LAN IP. When no LAN address
    can be detected the student URL is None and the caller prints the
    documented placeholder instead of a misleading link.
    """
    host = public_host or detect_lan_ip()
    result: dict[str, dict] = {}
    for key, base, container_port in (
        ("app_a", port_a_base, APP_A_PORT),
        ("app_b", port_b_base, APP_B_PORT),
    ):
        if base is None:
            continue
        port = host_port(base, index)
        result[key] = {
            "port": port,
            "container_port": container_port,
            "student": f"http://{host}:{port}/" if host else None,
            "local": f"http://localhost:{port}/",
        }
    return result


def validate_port_bases(students: int, port_a_base: int, port_b_base: int) -> None:
    """Every student needs a unique host port for both app ports."""
    for name, base in (("A", port_a_base), ("B", port_b_base)):
        if base < 1:
            raise ValueError(f"port {name} base must be positive")
        if host_port(base, students) > MAX_PORT:
            raise ValueError(f"port {name} range exceeds {MAX_PORT} for {students} students")
    a_ports = {host_port(port_a_base, i) for i in range(1, students + 1)}
    b_ports = {host_port(port_b_base, i) for i in range(1, students + 1)}
    if a_ports & b_ports:
        raise ValueError("the Option A and Option B host port ranges overlap")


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
    port_a_base: int | None = DEFAULT_PORT_A_BASE,
    port_b_base: int | None = DEFAULT_PORT_B_BASE,
    bind_address: str = "0.0.0.0",
    agents: bool = False,
) -> list[str]:
    """Docker arguments for one student container.

    Each student gets unique host ports for both challenge options
    (Option A 4172, Option B 4174), so many students can run the app at the
    same time on the same host IP. These are the ports start-app.sh binds; the
    optional split frontend server (4173) and nginx front (4175) are
    loopback-only extras that are not published here. The app is started by
    the entrypoint; the coding-agent IDE is OFF by default
    (AGENT_HOSTING_ENABLED=0) and only the explicit ``agents=True`` (CLI
    ``--agents``) creates the tmux session. The isolation invariants are
    asserted by scripts/tests/test_agent_containers.py: only the per-student
    named volumes are mounted, and there is no host home, no Docker socket, no
    host network and no shared IPC/PID namespace.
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
        # The app must listen on every interface for the port mapping, and
        # nothing may open a browser on the organizer's host.
        "-e",
        "MARINA_HOST=0.0.0.0",
        "-e",
        "BROWSER=/bin/true",
        "-e",
        "NO_BROWSER=true",
        "-e",
        "GEMINI_TELEMETRY_ENABLED=false",
        # The coding-agent IDE is opt-in; the app hosting below is always on.
        "-e",
        f"AGENT_HOSTING_ENABLED={1 if agents else 0}",
        "-e",
        "AGENT_APP_AUTOSTART=1",
        "-v",
        f"{codex_volume(index)}:{CODEX_HOME}",
        "-v",
        f"{gemini_volume(index)}:/home/node/.gemini",
        "-v",
        f"{workspace_volume(index)}:{WORKSPACE}",
        "-w",
        WORKSPACE,
    ]
    if port_a_base is not None:
        args += ["-p", f"{bind_address}:{host_port(port_a_base, index)}:{APP_A_PORT}"]
    if port_b_base is not None:
        args += ["-p", f"{bind_address}:{host_port(port_b_base, index)}:{APP_B_PORT}"]
    args += [image, "/usr/local/bin/agent-entrypoint.sh"]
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


def build_seed_args(index: int, image: str, repo: Path) -> list[str]:
    """One-shot helper that seeds the workspace volume as the student user.

    docker cp would leave the files owned by root, and the student container
    runs without CAP_CHOWN, so npm/pip could not write. The helper is a
    separate container: the student container still mounts only its own
    volumes.
    """
    return [
        "run",
        "--rm",
        "--user",
        "root",
        "-v",
        f"{workspace_volume(index)}:{WORKSPACE}",
        "-v",
        f"{repo}:/src:ro",
        image,
        "bash",
        "-lc",
        f"cp -a /src/. {WORKSPACE}/ && chown -R node:node {WORKSPACE}",
    ]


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
    port_a_base = None if args.no_ports else args.port_a_base
    port_b_base = None if args.no_ports else args.port_b_base
    if port_a_base is not None and port_b_base is not None:
        try:
            validate_port_bases(args.students, port_a_base, port_b_base)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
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
            port_a_base,
            port_b_base,
            args.bind_address,
            args.agents,
        )
        if args.dry_run:
            _run(["volume", "create", codex_volume(index)], True)
            _run(["volume", "create", gemini_volume(index)], True)
            _run(["volume", "create", workspace_volume(index)], True)
            _run(build_network_create_args(index), True)
            _run(build_seed_args(index, args.image, repo), True)
            _run(run_args, True)
            if args.bootstrap:
                _run(["exec", name, "bash", "-lc", f"cd {WORKSPACE} && bash .devcontainer/post-create.sh"], True)
            print(f"{name}: ready (dry run)")
            _print_ports(index, port_a_base, port_b_base, args.public_host)
            continue
        if _exists(["container", "inspect", name]):
            print(f"{name}: already exists, left untouched")
            continue
        if not _exists(["volume", "inspect", codex_volume(index)]):
            _run(["volume", "create", codex_volume(index)])
        if not _exists(["volume", "inspect", gemini_volume(index)]):
            _run(["volume", "create", gemini_volume(index)])
        if not _exists(["volume", "inspect", workspace_volume(index)]):
            _run(["volume", "create", workspace_volume(index)])
        if _volume_is_empty(index, args.image):
            seed_status = _run(build_seed_args(index, args.image, repo))
            if seed_status != 0:
                print(f"{name}: workspace seed failed", file=sys.stderr)
                return 1
        if not _exists(["network", "inspect", network_name(index)]):
            _run(build_network_create_args(index))
        if _run(run_args) != 0:
            print(f"{name}: docker run failed", file=sys.stderr)
            return 1
        if args.bootstrap:
            bootstrap_status = _run(
                ["exec", name, "bash", "-lc", f"cd {WORKSPACE} && bash .devcontainer/post-create.sh"]
            )
            if bootstrap_status != 0:
                print(f"{name}: post-create failed; run it manually in the container", file=sys.stderr)
                return 1
        print(f"{name}: ready")
        _print_ports(index, port_a_base, port_b_base, args.public_host)
    return 0


def _print_ports(
    index: int,
    port_a_base: int | None,
    port_b_base: int | None,
    public_host: str | None = None,
) -> None:
    urls = student_urls(index, port_a_base, port_b_base, public_host)
    for key, label in (("app_a", "app A"), ("app_b", "app B")):
        entry = urls.get(key)
        if entry is None:
            continue
        student = entry["student"] or f"http://<organizer-lan-ip>:{entry['port']}/"
        print(
            f"  {label}: {student}  (student browser)  "
            f"{entry['local']}  (this laptop)  (container {entry['container_port']})"
        )


def stop(args: argparse.Namespace) -> int:
    for index in range(1, args.students + 1):
        name = container_name(index)
        if args.dry_run:
            _run(["rm", "-f", name], True)
            _run(["network", "rm", network_name(index)], True)
            if args.purge:
                for volume in (codex_volume(index), gemini_volume(index), workspace_volume(index)):
                    _run(["volume", "rm", volume], True)
            print(f"{name}: stopped (dry run)")
            continue
        if _exists(["container", "inspect", name]):
            _run(["rm", "-f", name])
        if _exists(["network", "inspect", network_name(index)]):
            _run(["network", "rm", network_name(index)])
        if args.purge:
            for volume in (codex_volume(index), gemini_volume(index), workspace_volume(index)):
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
            "table {{.Names}}\t{{.Status}}\t{{.Ports}}",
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
        "--port-a-base",
        type=int,
        default=DEFAULT_PORT_A_BASE,
        help=f"host port of student 1 for Option A (container {APP_A_PORT}); student N gets base+N-1",
    )
    start_p.add_argument(
        "--port-b-base",
        type=int,
        default=DEFAULT_PORT_B_BASE,
        help=f"host port of student 1 for Option B (container {APP_B_PORT}); student N gets base+N-1",
    )
    start_p.add_argument("--no-ports", action="store_true", help="do not publish the app ports")
    start_p.add_argument(
        "--bind-address",
        default="0.0.0.0",
        help="host address the app ports bind to (default: all interfaces for LAN access)",
    )
    start_p.add_argument(
        "--public-host",
        default=None,
        help="hostname/IP students use to reach this laptop (default: auto-detect the LAN IP)",
    )
    start_p.add_argument(
        "--agents",
        action="store_true",
        help="also start the coding-agent IDE session (OFF by default; the app is always served)",
    )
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
