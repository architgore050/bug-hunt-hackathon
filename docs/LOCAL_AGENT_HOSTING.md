# Local multi-student app hosting

- Project: Bug Hunt CTF platform (Fall Back event, Software Development Club, VIT Bhopal University)
- Status: CURRENT deployment model for per-student app hosting: 35 student containers on one organizer laptop. Each container serves the Marina app on unique host ports; the coding-agent IDE is OFF by default and only starts with `--agents`. The cloud Codespace in [`CODESPACE_ORGANIZER_WIRING.md`](CODESPACE_ORGANIZER_WIRING.md) remains an alternative.
- Audience: organizers and the build team

This document covers running the per-student workspace as many isolated
containers on one organizer host instead of cloud Codespaces. The primary
purpose is app hosting: every student gets their own Marina app (Option A or B)
on their own host port. The workspace can additionally ship two coding agents,
launched by command when enabled: the OpenAI Codex CLI (`codex`) and the
open-source Gemini CLI (`gemini`). Aider is not part of this workspace. The
runner is [`scripts/run_agent_containers.py`](../scripts/run_agent_containers.py);
the image is built from [`codespace/Dockerfile`](../codespace/Dockerfile).

```bash
docker build -t fallback-agent:latest codespace/
# App hosting (the default): no agent session is created.
python3 scripts/run_agent_containers.py start --students 35 \
    --image fallback-agent:latest --repo /tmp/marina-codespace-a --bootstrap
# Optional coding-agent IDE on top (off by default).
python3 scripts/run_agent_containers.py start --students 35 \
    --image fallback-agent:latest --repo /tmp/marina-codespace-a --bootstrap --agents
python3 scripts/run_agent_containers.py status --students 35
python3 scripts/run_agent_containers.py stop --students 35          # volumes kept
python3 scripts/run_agent_containers.py stop --students 35 --purge  # credentials + chats deleted
```

`--bootstrap` runs `.devcontainer/post-create.sh` in each container (dependency
install). Without it the organizer runs it later, or installs dependencies
before the event.

Nothing is started automatically: `start` is the only command that creates
containers, and the entrypoint serves the app while keeping the agent IDE off
unless `AGENT_HOSTING_ENABLED=1` is set by `--agents`.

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
the mapping. On `start` the runner prints, for every student and every option,
the student link `http://<organizer-lan-ip>:<port>/` (the LAN IP is
auto-detected; override it with `--public-host`) plus
`http://localhost:<port>/` for a browser on the organizer's own laptop.
`status` shows the live mappings. Docker's published ports bypass most host
firewall rules (Docker writes its own iptables chains), so put the host on the
venue LAN only and do not expose it to an untrusted network.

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

A student must open every URL (the challenge app, the Codex or Google sign-in)
on their OWN laptop, never on the organizer's machine. The container has no
display, no X11 or Wayland socket, `DISPLAY`/`WAYLAND_DISPLAY` unset,
`NO_BROWSER=true` and `BROWSER=/bin/true` (a no-op opener); `xdg-open` and
`sensible-browser` are shadowed by wrappers that print the URL instead of
opening anything. Codex uses the device-code flow
(`codex login --device-auth`), and Gemini CLI prints the Google OAuth URL and
asks for the authorization code; both URLs are opened by the student on their
own device. The runner never mounts a display socket.

Verified: `xdg-open`/`sensible-browser` print the URL, `codex login` prints the
authorization URL, `gemini` printed the Google OAuth URL plus the
authorization-code prompt, and nothing can reach the organizer's desktop from
the container.

## 1. One host, one public IP, 35 OAuth sign-ins

All 35 students sit behind one organizer laptop and one venue network, so
OpenAI and Google see a single public (NAT) IP for every sign-in. MAC addresses
are link-local: they never leave the local network segment and are not visible
to a remote auth server, so they provide no separation to the providers. A
provider cannot tell 35 students apart from one office, school or dorm; what it
can see is a burst of 35 OAuth or device-code requests from one address in a
few minutes.

Realistic risks:

- Per-IP rate limits on the OAuth and device-code endpoints, so some students
  get HTTP 429 or a CAPTCHA while others succeed.
- Anti-abuse heuristics may challenge or temporarily block the address after a
  burst, which would affect every remaining student at once.
- Device codes expire (15 minutes for the Codex CLI), so a student who waits
  too long must request a new one; the Gemini authorization code also expires.
- A student who shares or reuses another student's credential would link two
  accounts to one person; this is a conduct violation, not an IP effect.

Mitigations:

- Stagger sign-in in waves (for example 5 students every 2 to 3 minutes) and
  log which student completed sign-in, never the token.
- Prefer the printed-URL flows: `codex login --device-auth` for Codex, and
  `gemini` for Gemini CLI, which prints the Google OAuth URL and asks for the
  authorization code. The browser leg can run on the student's own phone or
  laptop, so only the token exchange comes from the shared IP.
- Back off exponentially on 429 or CAPTCHA, and retry later instead of
  hammering the endpoint.
- One account per student, never a shared account, and never copy a credential
  file between containers.
- Keep the agent optional: a student who cannot sign in does the Level 3 work
  manually, exactly as without this path.

These thresholds are set by the providers and are not published; treat the
wave size as a starting point, not a verified limit.

## 2. Per-student persistence, durable session and relaunch

Each container gets three named volumes:

| Volume | Mount | Holds |
| --- | --- | --- |
| `fallback-agent-NN-codex` | `/home/node/.codex` (`$CODEX_HOME`) | Codex config, chat/session history, and the student's own OAuth credential (`auth.json`) |
| `fallback-agent-NN-gemini` | `/home/node/.gemini` | Gemini CLI settings, OAuth credential, chat sessions, checkpoints and shell history |
| `fallback-agent-NN-workspace` | `/workspaces/marina` | The challenge repository and the student's edits |

Named volumes survive `docker stop` and `docker rm`, so a container can be
recreated (new cap, new image) without losing chats or work. `stop` keeps the
volumes; only `stop --purge` deletes them. Nothing is shared between students:
every volume name embeds the student number and the runner never mounts one
student's volume into another container (asserted by
`scripts/tests/test_agent_containers.py`).

The workspace runs inside a durable tmux session (`agent`) with two shell
windows. Both CLIs are on PATH and the student types the launch command they
were told to use (`codex` or `gemini`). Closing the terminal or losing the
connection does not kill a running agent; re-attaching shows the same session:

```bash
docker exec -it fallback-agent-NN tmux attach -t agent   # re-attach
docker exec -it fallback-agent-NN tmux new-window -t agent  # another terminal
```

Multiple terminals per student work because tmux supports several clients and
windows; any terminal transport the organizer provides (see the access layer
below) can attach and re-attach.

On container start the entrypoint recreates the session. Both CLIs load their
cached credential and chat history from the per-student volumes, so relaunching
`codex` or `gemini` after a disconnect or a container restart does not ask for
a new login; Codex can continue the last chat with `codex resume --last`, and
Gemini resumes a chat from its own history. Verified: the volumes survive a
restart, tmux is recreated, and a marker written under `~/.gemini` was still
there after `docker restart`. A real signed-in resume remains unverified
without accounts.

## 3. Per-student isolation

Each container is created with:

- Its own bridge network (`fallback-agent-net-NN`) with inter-container
  communication disabled. Containers on different bridge networks have no
  path to each other; verified by starting an HTTP server in one container and
  confirming the other cannot connect while its own container can.
- Only its three named volumes. No host home, no `/var/run/docker.sock`, no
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

Measured with `docker stats --no-stream` on 2026-12-06 across the
`cs-harness-v2` and `cs-harness-v3` images (Gemini CLI was added in v3), each
container capped at 1 GiB during measurement so the cap would not distort the
reading. Docker's memory figure includes reclaimable page cache, so a value
varies between runs; the budget below uses the higher reading.

| Workload | Containers | Container RSS |
| --- | --- | --- |
| Idle (entrypoint + tmux session) | 1 / 5 / 10 | about 10 MiB each, no growth with count |
| Marina Option A app + tmux | 1 | 40 to 50 MiB |
| Codex CLI at `login --device-auth` | 1 | 197.5 MiB container total (codex process RSS 52 to 57 MB) |
| Gemini CLI at the OAuth code prompt | 1 | 237.5 MiB container total (293 MiB at the auth-method screen) |
| Option A `npm test` peak | 1 | 127 MiB in the last run, 327 MiB in an earlier run |
| Option B `pytest` peak | 1 | 122 to 136 MiB |

Extrapolation to 35 students, counting the heaviest measured states (a test
run at 327 MiB, a Gemini sign-in at 237.5 MiB and a Codex sign-in at
197.5 MiB, which do not all overlap but are budgeted as if they did):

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

- One container, one student, one set of credential volumes (`-codex` and
  `-gemini`). Never mount the same credential volume into two containers, and
  never copy `auth.json`, `oauth_creds.json` or `google_accounts.json` between
  them; that would merge two identities.
- Do not let students sign in through the organizer's already-logged-in
  browser. Use the printed-URL flows and let each student open the URL on their
  own phone or laptop, or use a fresh private window per student and close it
  afterwards.
- Disable password autofill and "stay signed in" on any shared browser
  profile. Never use a shared OS user session for several students' sign-ins.
- Before handing a container to the next student, run `codex logout` and
  `gemini` sign-out (or hand out a fresh container). At the end of the event,
  `stop --purge` deletes the credential volumes.
- The CLIs store credentials under `$CODEX_HOME` and `~/.gemini`, not in the
  workspace; the workspace volume can still contain a token if a student
  pastes one into a file, so treat all volumes as sensitive and purge them.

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
  with the chat file intact, shows zero capabilities, mounts only the three
  named volumes, blocks traffic between two students' containers while each
  reaches its own service, reaches `auth.openai.com` for OAuth, and purges
  cleanly.
- Verified port mapping: with two students running, host ports 4200/8200
  reached student 01's two servers and 4201/8201 reached student 02's, all
  four distinct at the same time. The real Marina app answered
  `/api/health` through the mapped port for both Option A (host 4200) and
  Option B (host 8300 in a one-off check).
- Verified both CLIs in a real container on the current image: `codex
  --version` (0.174.0) and `gemini --version` (0.72.0) print versions; the
  Gemini settings file disables telemetry and usage statistics; `gemini`
  printed the Google OAuth URL and the authorization-code prompt; mounts were
  only the three named volumes; a `~/.gemini` marker survived `docker restart`
  and the tmux session was recreated.
- Verified no-browser behaviour: `BROWSER=/bin/true`, `NO_BROWSER=true`, no
  `DISPLAY`, no X11 socket, `xdg-open`/`sensible-browser` print the URL,
  `codex login` printed the authorization URL, and nothing can reach the
  organizer's desktop.
- Verified durable session: tmux had two shell windows, a Gemini window was
  added while it ran, and after `docker restart` the session was recreated
  with the volume contents intact.
- The 15 offline runner tests and the measured RSS table above are real output.
- Unverified: a real signed-in Codex or Gemini resume (no accounts here), an
  active session's memory, the providers' actual per-IP rate limits and
  anti-abuse thresholds, a clean organizer-laptop host reserve, whether the
  Gemini CLI free individual allowance exists on event day (Google's own
  sources disagree; see `docs/AI_TOOLING_RESEARCH_AND_DECISION.md`), and the
  terminal access layer for 35 remote students. Re-measure the active session
  once one student is signed in, and re-run
  `python3 scripts/run_agent_containers.py budget --students 35 --memory 640m`
  with the real host total before the event.
