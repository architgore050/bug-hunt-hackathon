# Local multi-student agent hosting

- Project: Bug Hunt CTF platform (Fall Back event, Software Development Club, VIT Bhopal University)
- Status: CURRENT deployment model for the optional Level 3 coding-agent path: 35 student containers on one organizer laptop. The cloud Codespace in [`CODESPACE_ORGANIZER_WIRING.md`](CODESPACE_ORGANIZER_WIRING.md) remains an alternative.
- Audience: organizers and the build team

This document covers running the optional coding-agent workspace as many
isolated containers on one organizer host instead of cloud Codespaces. The
runner is [`scripts/run_agent_containers.py`](../scripts/run_agent_containers.py);
the image is built from [`codespace/Dockerfile`](../codespace/Dockerfile).

```bash
docker build -t fallback-agent:latest codespace/
python3 scripts/run_agent_containers.py start --students 35 \
    --image fallback-agent:latest --repo /tmp/marina-codespace-a --bootstrap
python3 scripts/run_agent_containers.py status --students 35
python3 scripts/run_agent_containers.py stop --students 35          # volumes kept
python3 scripts/run_agent_containers.py stop --students 35 --purge  # credentials + chats deleted
```

`--bootstrap` runs `.devcontainer/post-create.sh` in each container (dependency
install). Without it the organizer runs it later, or installs dependencies
before the event.

## 1. One host, one public IP, 35 OAuth sign-ins

All 35 students sit behind one organizer laptop and one venue network, so
OpenAI sees a single public (NAT) IP for every sign-in. MAC addresses are
link-local: they never leave the local network segment and are not visible to a
remote auth server, so they provide no separation to the provider. The provider
cannot tell 35 students apart from one office, school or dorm; what it can see
is a burst of 35 OAuth or device-code requests from one address in a few
minutes.

Realistic risks:

- Per-IP rate limits on the OAuth and device-code endpoints, so some students
  get HTTP 429 or a CAPTCHA while others succeed.
- Anti-abuse heuristics may challenge or temporarily block the address after a
  burst, which would affect every remaining student at once.
- Device codes expire (15 minutes for the Codex CLI), so a student who waits
  too long must request a new one.
- A student who shares or reuses another student's credential would link two
  accounts to one person; this is a conduct violation, not an IP effect.

Mitigations:

- Stagger sign-in in waves (for example 5 students every 2 to 3 minutes) and
  log which student completed sign-in, never the token.
- Prefer `codex login --device-auth`: the browser leg can run on the student's
  own phone or laptop, so only the token exchange comes from the shared IP.
- Back off exponentially on 429 or CAPTCHA, and retry later instead of
  hammering the endpoint.
- One account per student, never a shared account, and never copy a credential
  file between containers.
- Keep the agent optional: a student who cannot sign in does the Level 3 work
  manually, exactly as without this path.

These thresholds are set by OpenAI and are not published; treat the wave size
as a starting point, not a verified limit.

## 2. Per-student persistence

Each container gets two named volumes:

| Volume | Mount | Holds |
| --- | --- | --- |
| `fallback-agent-NN-codex` | `/home/node/.codex` (`$CODEX_HOME`) | Codex config, chat/session history, and the student's own OAuth credential (`auth.json`) |
| `fallback-agent-NN-workspace` | `/workspaces/marina` | The challenge repository and the student's edits |

Named volumes survive `docker stop` and `docker rm`, so a container can be
recreated (new cap, new image) without losing chats or work. `stop` keeps the
volumes; only `stop --purge` deletes them. Nothing is shared between students:
every volume name embeds the student number and the runner never mounts one
student's volume into another container (asserted by
`scripts/tests/test_agent_containers.py`).

## 3. Per-student isolation

Each container is created with:

- Its own bridge network (`fallback-agent-net-NN`) with inter-container
  communication disabled. Containers on different bridge networks have no
  path to each other; verified by starting an HTTP server in one container and
  confirming the other cannot connect while its own container can.
- Only its two named volumes. No host home, no `/var/run/docker.sock`, no
  shared IPC/PID/UTS namespace, no `--privileged`.
- `--cap-drop ALL` and `--security-opt no-new-privileges`; `/proc/self/status`
  shows zero effective, permitted and bounding capabilities.
- A hard memory cap with swap disabled (`--memory` equals `--memory-swap`), a
  CPU quota and a PID limit, so one student's runaway test run cannot take the
  host down.

The agent database and state (Codex sessions, the app's SQLite files) live
inside the student's own volumes, so there is no shared home directory, no
shared database file and no shared socket. Do not give students access to the
host Docker socket or the `docker` group: that is root-equivalent and would
defeat all of the above.

## 4. RAM budget (measured)

Measured with `docker stats --no-stream` on 2026-12-06, image
`cs-harness-verify` (built from `codespace/Dockerfile`), each container capped
at 1 GiB during measurement so the cap would not distort the reading:

| Workload | Containers | Container RSS |
| --- | --- | --- |
| Idle (`sleep infinity`) | 1 / 5 / 10 | 0.5 MiB each, no growth with count |
| Marina Option A app (`npm start`) | 1 / 5 / 10 | 57.5 MiB max, about 47 MiB average at 10 |
| Codex CLI at `login --device-auth` | 1 | 205.7 MiB container total (codex process RSS 53.5 MB), app also running |
| Option A `npm test` peak | 1 | 327 MiB |
| Option B `pytest` peak | 1 | 130 MiB |

Extrapolation to 35 students, counting the two heaviest measured states (a
test run at 327 MiB and a Codex sign-in at 206 MiB, which do not overlap
perfectly but are budgeted as if they did):

- 35 x 640 MiB cap = 21.9 GiB. With a 6 GiB reserve for the host OS, browser,
  editor and Docker daemon: 27.9 GiB of 32 GiB, about 4.1 GiB headroom. **Fits.**
- 35 x 768 MiB cap = 26.3 GiB + 6 GiB = 32.3 GiB. **Does not fit.**
- 35 x 1 GiB cap = 35 GiB + 6 GiB = 41 GiB. **Does not fit.**

The 6 GiB host reserve is an assumption, not a measurement: this measurement
host was shared with other workloads, so a clean organizer-laptop baseline
could not be taken. The measured per-container numbers are real; the active
agent-session number is not, because a signed-in Codex session could not be
measured without a ChatGPT account. Use the cap as the guarantee: with
`--memory 640m` the kernel enforces the ceiling even if a session grows.

Reductions, in order of value, if the budget is tight:

1. Keep the 640 MiB cap; do not raise it to 768 MiB or above.
2. Never run a model server per container. Codex is a thin client and the model
   runs remotely; this is already the case.
3. Shared read-only image layers cost no per-container RAM. The 3.3 GB image is
   stored once, and page cache is reclaimable under pressure; only the small
   writable layers and volumes grow per student.
4. Serialize heavy phases: ask students not to run the full test suite while a
   long agent turn is running (the 327 MiB test peak plus an active session is
   the worst case).
5. Use an Option-A-only image (no Python, nginx or the extra Python runtime) if
   every team locks Option A; it trims image size and page cache, not the cap.
6. Split across two organizer laptops if the measured active-session figure
   turns out higher than the cap allows.

## 5. Simultaneous multi-account operation and autologin

One device with autologin features is the main way credentials leak between
students. Rules for the organizer host:

- One container, one student, one `$CODEX_HOME` volume. Never mount the same
  credential volume into two containers, and never copy `auth.json` between
  them.
- Do not let students sign in through the organizer's already-logged-in
  browser. Use the device-code flow and let each student open the URL on their
  own phone or laptop, or use a fresh private window per student and close it
  afterwards.
- Disable password autofill and "stay signed in" on any shared browser
  profile. Never use a shared OS user session for several students' sign-ins.
- Before handing a container to the next student, run `codex logout` inside it
  (or hand out a fresh container). At the end of the event, `stop --purge`
  deletes the credential volumes.
- Codex stores its credential under `$CODEX_HOME`, not in the workspace; the
  workspace volume can still contain a token if a student pastes one into a
  file, so treat both volumes as sensitive and purge them.

## Access layer (open decision, not included in the runner)

The runner provisions containers but publishes no host ports by default. How a
student reaches their container is an organizer decision:

- Organizer-supervised use: `docker exec -it fallback-agent-NN bash` on the
  host.
- Optional app preview: `start --port-base 4200` publishes the Marina app of
  student NN on `127.0.0.1:4200+NN-1` only; use `--bind-address 0.0.0.0` plus a
  firewall rule if the app must be reachable over the venue LAN.
- A per-student terminal or SSH service is the scalable option for 35 students
  on their own laptops, but it is not implemented here. If it is added, give
  each student their own credentials and keep the Docker socket on the host.

## Verified and unverified

- Verified on 2026-12-06 in this sandbox: the runner starts 2 real containers,
  seeds the workspace, survives `docker restart` with the chat file intact,
  shows zero capabilities, mounts only the two named volumes, blocks traffic
  between two students' containers while each reaches its own service, reaches
  `auth.openai.com` for OAuth, and purges cleanly. The 11 offline runner tests
  and the measured RSS table above are real output.
- Unverified: a signed-in Codex session's memory, the provider's actual per-IP
  rate limits and anti-abuse thresholds, a clean organizer-laptop host reserve,
  and the access layer for 35 remote students. Re-measure the active session
  once one student is signed in, and re-run
  `python3 scripts/run_agent_containers.py budget --students 35 --memory 640m`
  with the real host total before the event.
