"""Offline tests for scripts/run_agent_containers.py (no Docker daemon needed).

Run directly: python scripts/tests/test_agent_containers.py
Not collected by pytest (scripts/ is outside the test path), mirroring
scripts/tests/test_drain_logic.py; ci.yml's source-hygiene job runs it.

The runner provisions 35 containers on one organizer host, so the invariants
that matter are the isolation ones: every student gets distinct volumes and a
distinct network, no host home or Docker socket is ever mounted, and every
container carries a memory cap. These tests assert the generated docker
arguments directly and exercise the CLI in --dry-run mode.
"""

import argparse
import importlib.util
import pathlib
import subprocess
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parent.parent.parent
SCRIPT = REPO / "scripts" / "run_agent_containers.py"
MIB = 1024**2
GIB = 1024**3


def load_runner():
    spec = importlib.util.spec_from_file_location("run_agent_containers", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class NamesTest(unittest.TestCase):
    def test_per_student_names_are_distinct(self):
        runner = load_runner()
        containers = {runner.container_name(i) for i in range(1, 36)}
        codex = {runner.codex_volume(i) for i in range(1, 36)}
        workspaces = {runner.workspace_volume(i) for i in range(1, 36)}
        networks = {runner.network_name(i) for i in range(1, 36)}
        self.assertEqual(len(containers), 35)
        self.assertEqual(len(codex), 35)
        self.assertEqual(len(workspaces), 35)
        self.assertEqual(len(networks), 35)
        self.assertTrue(
            all("01" in name or "35" in name for name in (runner.container_name(1), runner.container_name(35)))
        )


class RunArgsIsolationTest(unittest.TestCase):
    def run_args(self, index):
        runner = load_runner()
        return runner.build_run_args(index, "fallback-agent:latest", "640m", "1", 512)

    def test_no_host_mounts_and_no_shared_namespaces(self):
        args = self.run_args(7)
        joined = " ".join(args)
        self.assertNotIn("/var/run/docker.sock", joined)
        self.assertNotIn("--privileged", args)
        self.assertNotIn("--pid", args)
        self.assertNotIn(
            "host", [args[i + 1] for i, arg in enumerate(args) if arg in ("--network", "--ipc", "--pid", "--uts")]
        )
        mounts = [args[i + 1] for i, arg in enumerate(args) if arg == "-v"]
        self.assertEqual(len(mounts), 3)
        for mount in mounts:
            source = mount.split(":")[0]
            self.assertNotIn("/", source, "only named volumes may be mounted")
            self.assertTrue(source.startswith("fallback-agent-07-"))
        self.assertIn("fallback-agent-07-codex:/home/node/.codex", mounts)
        self.assertIn("fallback-agent-07-gemini:/home/node/.gemini", mounts)
        self.assertIn("fallback-agent-07-workspace:/workspaces/marina", mounts)

    def test_memory_cap_and_hardening(self):
        args = self.run_args(3)
        self.assertEqual(args[args.index("--memory") + 1], "640m")
        self.assertEqual(args[args.index("--memory-swap") + 1], "640m")
        self.assertEqual(args[args.index("--cap-drop") + 1], "ALL")
        self.assertEqual(args[args.index("--security-opt") + 1], "no-new-privileges")
        self.assertEqual(args[args.index("--pids-limit") + 1], "512")
        self.assertIn("--cpus", args)
        self.assertEqual(args[args.index("--network") + 1], "fallback-agent-net-03")

    def test_no_browser_and_app_bind_env(self):
        args = self.run_args(4)
        self.assertIn("BROWSER=/bin/true", args)
        self.assertIn("NO_BROWSER=true", args)
        self.assertIn("GEMINI_TELEMETRY_ENABLED=false", args)
        self.assertIn("MARINA_HOST=0.0.0.0", args)
        self.assertNotIn("DISPLAY", " ".join(args))
        self.assertNotIn("WAYLAND_DISPLAY", " ".join(args))
        self.assertEqual(args[-1], "/usr/local/bin/agent-entrypoint.sh")

    def test_no_two_students_share_a_volume_or_network(self):
        runner = load_runner()
        volumes = []
        networks = []
        for index in range(1, 36):
            args = runner.build_run_args(index, "img", "640m", "1", 512)
            volumes += [args[i + 1].split(":")[0] for i, arg in enumerate(args) if arg == "-v"]
            networks.append(args[args.index("--network") + 1])
        self.assertEqual(len(volumes), 105)
        self.assertEqual(len(set(volumes)), 105, "every student must have distinct codex, gemini and workspace volumes")
        self.assertEqual(len(set(networks)), 35)

    def test_port_mapping_is_unique_per_student_and_dual(self):
        runner = load_runner()
        first = runner.build_run_args(1, "img", "640m", "1", 512)
        last = runner.build_run_args(35, "img", "640m", "1", 512)
        self.assertIn("0.0.0.0:4200:4173", first)
        self.assertIn("0.0.0.0:8200:8081", first)
        self.assertIn("0.0.0.0:4234:4173", last)
        self.assertIn("0.0.0.0:8234:8081", last)
        host_ports = []
        for index in range(1, 36):
            args = runner.build_run_args(index, "img", "640m", "1", 512)
            host_ports += [args[i + 1].split(":")[1] for i, arg in enumerate(args) if arg == "-p"]
        self.assertEqual(len(host_ports), 70)
        self.assertEqual(len(set(host_ports)), 70, "every student and option needs a unique host port")

    def test_ports_can_be_disabled_and_customised(self):
        runner = load_runner()
        self.assertNotIn("-p", runner.build_run_args(1, "img", "640m", "1", 512, None, None))
        custom = runner.build_run_args(2, "img", "640m", "1", 512, 5000, 6000, "127.0.0.1")
        self.assertIn("127.0.0.1:5001:4173", custom)
        self.assertIn("127.0.0.1:6001:8081", custom)

    def test_agent_hosting_is_off_by_default_and_opt_in(self):
        runner = load_runner()
        default = runner.build_run_args(1, "img", "640m", "1", 512)
        self.assertIn("AGENT_HOSTING_ENABLED=0", default)
        self.assertIn("AGENT_APP_AUTOSTART=1", default)
        with_agents = runner.build_run_args(1, "img", "640m", "1", 512, agents=True)
        self.assertIn("AGENT_HOSTING_ENABLED=1", with_agents)

    def test_student_urls_use_the_public_host_and_localhost(self):
        runner = load_runner()
        urls = runner.student_urls(2, 4200, 8200, "10.0.0.5")
        self.assertEqual(urls["app_a"]["student"], "http://10.0.0.5:4201/")
        self.assertEqual(urls["app_a"]["local"], "http://localhost:4201/")
        self.assertEqual(urls["app_a"]["container_port"], 4173)
        self.assertEqual(urls["app_b"]["student"], "http://10.0.0.5:8201/")
        self.assertEqual(urls["app_b"]["local"], "http://localhost:8201/")
        self.assertEqual(urls["app_b"]["container_port"], 8081)
        # no ports -> no URLs
        self.assertEqual(runner.student_urls(2, None, None, "10.0.0.5"), {})

    def test_detect_lan_ip_never_raises(self):
        runner = load_runner()
        ip = runner.detect_lan_ip()
        self.assertTrue(ip is None or isinstance(ip, str))

    def test_overlapping_port_ranges_rejected(self):
        runner = load_runner()
        with self.assertRaises(ValueError):
            runner.validate_port_bases(35, 4200, 4234)
        with self.assertRaises(ValueError):
            runner.validate_port_bases(35, 65510, 8200)
        runner.validate_port_bases(35, 4200, 8200)

    def test_network_disables_inter_container_communication(self):
        runner = load_runner()
        args = runner.build_network_create_args(5)
        self.assertIn("com.docker.network.bridge.enable_icc=false", args)
        self.assertIn("fallback-agent-net-05", args)

    def test_workspace_seed_chowns_to_the_student_user(self):
        runner = load_runner()
        args = runner.build_seed_args(6, "img", pathlib.Path("/tmp/ws"))
        self.assertEqual(args[:4], ["run", "--rm", "--user", "root"])
        mounts = [args[i + 1] for i, arg in enumerate(args) if arg == "-v"]
        self.assertEqual(mounts[0], "fallback-agent-06-workspace:/workspaces/marina")
        self.assertEqual(mounts[1], "/tmp/ws:/src:ro")
        self.assertIn("chown -R node:node", args[-1])
        self.assertNotIn("fallback-agent-06-codex", " ".join(args))


class MemoryTest(unittest.TestCase):
    def test_memory_bytes(self):
        runner = load_runner()
        self.assertEqual(runner.memory_bytes("640m"), 640 * MIB)
        self.assertEqual(runner.memory_bytes("1g"), GIB)
        self.assertEqual(runner.memory_bytes("524288000"), 524288000)
        with self.assertRaises(ValueError):
            runner.memory_bytes("banana")
        with self.assertRaises(ValueError):
            runner.memory_bytes("0m")

    def test_budget_fits_at_640m_and_does_not_at_1g(self):
        runner = load_runner()
        fits = runner.budget(35, "640m", "32g", "6g")
        self.assertTrue(fits["fits"])
        self.assertEqual(fits["containers"], 35 * 640 * MIB)
        self.assertGreater(fits["headroom"], 3 * GIB)
        overflow = runner.budget(35, "1g", "32g", "6g")
        self.assertFalse(overflow["fits"])
        self.assertLess(overflow["headroom"], 0)

    def test_parse_students_bounds(self):
        runner = load_runner()
        self.assertEqual(runner.parse_students("35"), 35)
        for bad in ("0", "65", "-1", "many"):
            with self.assertRaises(argparse.ArgumentTypeError):
                runner.parse_students(bad)


class CliDryRunTest(unittest.TestCase):
    def test_start_dry_run_prints_isolated_commands_without_docker(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp)
            (repo / ".devcontainer").mkdir()
            (repo / ".devcontainer" / "post-create.sh").write_text("#!/usr/bin/env bash\n", encoding="utf-8")
            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "start",
                    "--students",
                    "2",
                    "--repo",
                    str(repo),
                    "--public-host",
                    "10.9.8.7",
                    "--dry-run",
                ],
                cwd=REPO,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("docker run", result.stdout)
            self.assertEqual(result.stdout.count(" run -d "), 2)
            self.assertIn("fallback-agent-01-codex:/home/node/.codex", result.stdout)
            self.assertIn("fallback-agent-02-codex:/home/node/.codex", result.stdout)
            self.assertIn("-p 0.0.0.0:4200:4173", result.stdout)
            self.assertIn("-p 0.0.0.0:8200:8081", result.stdout)
            self.assertIn("AGENT_HOSTING_ENABLED=0", result.stdout)
            self.assertIn("http://10.9.8.7:4200/", result.stdout)
            self.assertIn("http://localhost:4200/", result.stdout)
            self.assertIn("http://10.9.8.7:8200/", result.stdout)
            self.assertIn("/usr/local/bin/agent-entrypoint.sh", result.stdout)
            self.assertNotIn("/var/run/docker.sock", result.stdout)
            self.assertNotIn("/home/archit", result.stdout)
            self.assertEqual(result.stdout.count("network create"), 2)

    def test_budget_cli(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "budget", "--students", "35", "--memory", "640m"],
            cwd=REPO,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("fits", result.stdout)
        overflow = subprocess.run(
            [sys.executable, str(SCRIPT), "budget", "--students", "35", "--memory", "1g"],
            cwd=REPO,
            capture_output=True,
            text=True,
        )
        self.assertEqual(overflow.returncode, 1)
        self.assertIn("DOES NOT FIT", overflow.stdout)


if __name__ == "__main__":
    unittest.main()
