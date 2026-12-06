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

## App ports and LAN access

Every student container publishes BOTH challenge app ports on the organizer
host, each student on a different host port, so all 35 can run the app at the
same time on the same host IP:

| Student | Option A app (container 4173) | Option B app (container 8081) |
| --- | --- | --- |
| 01 | 4200 | 8200 |
| 02 | 4201 | 8201 |
| ... | 4200 + N - 1 | 8200 + N - 1 |
| 35 | 4234 | 8234 |

`--port-a-base` / `--port-b-base` change the bases, `--bind-address` changes
the bind address (default `0.0.0.0` for LAN access), and `--no-ports` disables
the mapping. The runner prints each student's URLs on `start`, and `status`
shows the live mappings. Docker's published ports bypass most host firewall
rules (Docker writes its own iptables chains), so put the host on the venue LAN
only and do not expose it to an untrusted network.

Inside the container the app must listen on every interface, because the port
mapping forwards to the container address, not to its loopback. The assembled
workspace ships `start-app.sh`, which starts either option correctly:

```bash
bash start-app.sh     # Option A: MARINA_HOST=0.0.0.0 npm start (4173)
                      # Option B: python -m uvicorn main:app --host 0.0.0.0 --port 8081
```

The Marina app uses relative URLs only, so every link and asset keeps working
through the mapped port; a student opens `http://<organizer-lan-ip>:<port>/`
once and stays on that origin.

## No browser on the organizer host

A student must open every URL (the challenge app, the ChatGPT sign-in) on
their OWN laptop, never on the organizer's machine. The container has no
display, no X11 or Wayland socket, `DISPLAY`/`WAYLAND_DISPLAY` unset and
`BROWSER=/bin/false`; `xdg-open` and `sensible-browser` are shadowed by
wrappers that print the URL instead of opening anything. Codex uses the
device-code flow (`codex login --device-auth`) and prints the URL, which the
student opens on their own device. The runner never mounts a display socket.

Verified: `xdg-open`/`sensible-browser` print the URL, `codex login` prints the
authorization URL without launching anything, and the host had no new browser
process before and after.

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

## 2. Per-student persistence, durable session and relaunch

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

The agent runs inside a durable tmux session (`agent`) with a `codex` window
and a `shell` window. Closing the terminal or losing the connection does not
kill the agent; re-attaching shows the same running session:

```bash
docker exec -it fallback-agent-NN tmux attach -t agent   # re-attach
docker exec -it fallback-agent-NN tmux new-window -t agent  # another terminal
```

Multiple terminals per student work because tmux supports several clients and
windows; any terminal transport the organizer provides (see the access layer
below) can attach and re-attach.

On container start the entrypoint recreates the session. If Codex is already
signed in (`codex login status` succeeds from the cached credential in
`$CODEX_HOME`), the `codex` window runs `codex resume --last` and continues the
most recent chat with no re-login; otherwise it prints the device-code
instructions and leaves a shell. A container restart therefore loses the
running process but not the chat, the credential or the workspace: the session
is resumed from the volume. Verified with a stub Codex for the credential
branch and with a real restart for the volume and session recreation; the real
signed-in resume remains unverified without a ChatGPT account.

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

Measured with `docker stats --no-stream` on 2026-12-06, image `cs-harness-v2`
(built from `codespace/Dockerfile`, including the tmux entrypoint), each
container capped at 1 GiB during measurement so the cap would not distort the
reading:

| Workload | Containers | Container RSS |
| --- | --- | --- |
| Idle (entrypoint + tmux session) | 1 / 5 / 10 | about 10 MiB each, no growth with count |
| Marina Option A app + tmux | 1 | 40.4 MiB |
| Codex CLI at `login --device-auth` | 1 | 197.5 MiB container total (codex process RSS 52 MB) |
| Option A `npm test` peak | 1 | 127 MiB in the last run, 327 MiB in an earlier run |
| Option B `pytest` peak | 1 | 122 MiB |

Extrapolation to 35 students, counting the two heaviest measured states (a
test run at 327 MiB and a Codex sign-in at 197.5 MiB, which do not overlap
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

## Access layer

The app ports are published as described above, so a student's browser reaches
their own container over the LAN. A terminal transport is still an organizer
decision:

- Organizer-supervised use: `docker exec -it fallback-agent-NN tmux attach -t agent`
  on the host.
- For 35 students on their own laptops, a per-student terminal or SSH service
  is required. It is not implemented here, and it must not hand out the host
  Docker socket or `docker` group: that is root-equivalent and defeats the
  isolation above. If it is added, give each student their own credentials.

The `--bind-address` default exposes only the two app ports, never a shell.

## Verified and unverified

- Verified on 2026-12-06 in this sandbox: the runner starts real containers,
  seeds the workspace owned by the student user, survives `docker restart`
  with the chat file intact, shows zero capabilities, mounts only the two named
  volumes, blocks traffic between two students' containers while each reaches
  its own service, reaches `auth.openai.com` for OAuth, and purges cleanly.
- Verified port mapping: with two students running, host ports 4200/8200
  reached student 01's two servers and 4201/8201 reached student 02's, all
  four distinct at the same time. The real Marina app answered
  `/api/health` through the mapped port for both Option A (host 4200) and
  Option B (host 8300 in a one-off check).
- Verified no-browser behaviour: `BROWSER=/bin/false`, no `DISPLAY`, no X11
  socket, `xdg-open`/`sensible-browser` print the URL, `codex login` printed
  the authorization URL and the host gained no browser process.
- Verified durable session: tmux had the `codex` and `shell` windows, a third
  window was added while it ran, and after `docker restart` the session was
  recreated with the chat marker still in the volume. The cached-credential
  branch was verified with a stub Codex: it called `login status` then
  `resume --last`, and with a failing status it printed the device-code
  instructions without calling `resume`.
- The 15 offline runner tests and the measured RSS table above are real output.
- Unverified: a real signed-in Codex resume (no ChatGPT account here), an
  active session's memory, the provider's actual per-IP rate limits and
  anti-abuse thresholds, a clean organizer-laptop host reserve, and the
  terminal access layer for 35 remote students. Re-measure the active session
  once one student is signed in, and re-run
  `python3 scripts/run_agent_containers.py budget --students 35 --memory 640m`
  with the real host total before the event.
