# Local multi-student agent pool (organizer laptop)

Status: organizer-facing deployment guide, implemented and measured on
2026-12-06 on a 24-core Linux host with about 30 GiB RAM and Docker 29. The
35-student figures are an extrapolation from real 1, 5 and 10 container
measurements, not a 35-container run (see section 10). The event AI policy is
unchanged: this pool is an optional, organizer-gated capability, and using it
for scored work still requires the recorded decision described in
`docs/CODESPACE_PARTICIPANT_GUIDE.md` section 6.

Deployment model: the owner direction is that the agent containers run locally
on one organizer laptop for 35 students, not in cloud Codespaces. Each student
gets their own container, own agent state, own app instance and own host port,
and reaches it from their own laptop over the LAN. The Codespace definition in
each challenge tree remains an optional alternative.

Implementation:
`scripts/agent_pool/agent_pool.sh` (lifecycle, sign-in, app launch, ports,
measurement) and `scripts/agent_pool/Dockerfile` (one read-only image).

## 1. Topology

- One image (`bughunt-agent:local`) based on the Python 3.12 devcontainer (the
  FastAPI challenge runtime) plus Node 22 for the Gemini CLI, with
  `@google/gemini-cli@0.72.0` pinned and `tmux` installed. Image layers are
  read-only and shared by all containers; they are not per-student memory.
- Per student, one long-lived container running as `vscode` (uid 1000) with:
  - a named volume `bughunt-agent-state-NN` at `/home/vscode/.gemini`
    (settings, OAuth credential, chat sessions, checkpoints, shell history),
  - a workspace bind mount `$AGENT_WORKSPACES_ROOT/student-NN` at `/workspace`,
  - unique published host ports for the app (section 3),
  - its own home directory, `/tmp` tmpfs, network namespace, memory cap
    (`512m` default), one CPU, 256 pids and `no-new-privileges`,
  - no container-runtime socket and no host path other than its workspace.
- There is no database server and no shared database file. Gemini CLI state is
  JSON plus session files under `/home/vscode/.gemini`, observed after a real
  run as `settings.json`, `state.json`, `projects.json`, `history/` and
  `tmp/<project>/chats/`.

## 2. Commands

```bash
scripts/agent_pool/agent_pool.sh build           # once
scripts/agent_pool/agent_pool.sh start           # 35 containers
scripts/agent_pool/agent_pool.sh start 5         # or a smaller count
scripts/agent_pool/agent_pool.sh ports 5         # student -> unique URLs
scripts/agent_pool/agent_pool.sh app 7           # run the app in tmux
scripts/agent_pool/agent_pool.sh agent 7         # durable agent session
scripts/agent_pool/agent_pool.sh attach 7 app    # re-attach after disconnect
scripts/agent_pool/agent_pool.sh sessions 7
scripts/agent_pool/agent_pool.sh signin 7
scripts/agent_pool/agent_pool.sh shell 7         # extra independent terminal
scripts/agent_pool/agent_pool.sh measure 1 5 10
scripts/agent_pool/agent_pool.sh status
scripts/agent_pool/agent_pool.sh stop            # keep volumes
scripts/agent_pool/agent_pool.sh destroy --yes   # remove volumes too
```

Student numbers are 1-based. Keep a roster mapping student -> number and never
reassign a number: the volume with that number holds the previous student's
credential and chat history.

## 3. Port map and reaching the app from the student's laptop

Each container publishes both app ports on unique host ports:

| Student i | Node app (container 4173) | FastAPI app (container 8081) |
|---|---|---|
| 1 | host 41000 | host 42000 |
| 2 | host 41001 | host 42001 |
| ... | ... | ... |
| 35 | host 41034 | host 42034 |

Formula: Node `41000 + i - 1`, FastAPI `42000 + i - 1`
(`AGENT_APP_A_PORT_BASE` / `AGENT_APP_B_PORT_BASE`). The student opens
`http://<organizer-lan-ip>:<their port>/` on their own laptop. `ports` prints
the full table with the detected LAN IP; set `AGENT_LAN_IP` if the detected
address is not the one students use (for example a Tailscale or Wi-Fi address).

The app uses relative URLs only. Verified: neither challenge tree contains an
absolute `localhost:4173` or `localhost:8081` link, so every page and API call
follows whatever host and port the student opened. The app must listen on
`0.0.0.0` inside the container: the pool sets `MARINA_HOST=0.0.0.0` for the Node
variant, and the FastAPI variant is started with `--host 0.0.0.0`.

Operational notes:

- Docker publishes on `0.0.0.0` by default, so students on the same LAN can
  reach their port. Confirm with `ss -ltn` that the ports are bound.
- If the organizer firewall is enabled, allow the range (for example
  `sudo ufw allow 41000:42034/tcp`). Wi-Fi client isolation or AP isolation
  will block students even when the firewall is open; use a network that
  allows client-to-client traffic.
- Host ports are pre-checked before `start`; a busy port aborts with the port
  number instead of a Docker error.
- The port mapping stays published for the life of the container, even if the
  app inside it has exited. A connection reset means the app is not running,
  not that the port is wrong.

## 4. URLs open on the student's laptop, never on the organizer host

- The image sets `NO_BROWSER=true` (Gemini CLI prints the authorization URL and
  asks for the code instead of launching a browser) and `BROWSER=/bin/true` (any
  other tool honoring `$BROWSER` is a no-op).
- Containers have no `DISPLAY`, no `/tmp/.X11-unix`, no X11 socket mount and no
  `xdg-open` binary. There is no path from a container to the organizer's
  desktop browser. Verified in a live container: `DISPLAY=unset`, the X11
  socket directory is absent, `xdg-open` is not installed, `$BROWSER` exits 0
  without opening anything, and the only mounts are the student's workspace and
  volume.
- Sign-in was verified interactively in a container: the CLI prints an OAuth
  URL with `redirect_uri=https://codeassist.google.com/authcode` and prompts
  `Enter the authorization code:`. The student opens that URL in their own
  browser and pastes the code back. No inbound callback, no host networking and
  no published OAuth port are needed.
- Same rule for the app: the student opens the mapped URL themselves. Nothing
  in the pool starts a browser.

## 5. Many accounts on one host and network

What providers can actually see:

- MAC addresses are link-local and never reach a remote auth server. Measured:
  two containers had different interface MACs, and neither is sent to Google.
- The shared signal is the public egress IP. Measured: two containers reported
  the same public IP (equal SHA-256 prefix), because the host NATs them. The
  address itself is deliberately not recorded here.
- Everything else (account, OAuth client, user agent) is per student.

Realistic risks:

- Per-IP rate limiting or anti-abuse heuristics at the provider. Many accounts
  signing in and calling the API from one IP can be throttled or challenged
  even when each account is within its own quota. This is provider behavior,
  not a competition rule, and the event cannot guarantee otherwise.
- Simultaneous OAuth logins in one browser. If two students use the same
  browser profile, the second sign-in can silently replace the first account,
  and a code can be pasted into the wrong container.
- Accidental credential sharing if a volume is reused or copied. Copying
  `oauth_creds.json` or `google_accounts.json` between students would merge
  identities and is forbidden.
- Autologin across students. The CLI loads cached credentials from
  `~/.gemini` at startup, so a signed-in container logs in automatically on
  restart. That is safe only while the volume is per student; reusing a volume
  would silently resume the previous student's account.
- Quota confusion. Quota is per account, but IP-level throttling is shared.

Mitigations:

- One named volume per student, one account per volume, never copy credential
  files. `destroy --yes` clears them at the end.
- Staggered sign-in: a few students at a time, complete each one.
- One browser profile or incognito window per student for sign-in, closed
  afterwards.
- Do not create Google accounts or automate sign-in. Each student uses their
  own account and accepts Google's terms.
- Watch provider errors and back off instead of retrying aggressively.

## 6. Durable sessions and multiple terminals

The agent and the app run inside `tmux` in the student's container:

- `agent 7` attaches to the `agent` session, or creates it and runs `gemini`.
  Closing the terminal or losing Wi-Fi detaches; the agent keeps running.
  `attach 7 agent` returns to it. If the CLI exited, the session ends and the
  next `agent 7` starts it again.
- `app 7` does the same for the challenge app in the `app` session.
- `shell 7` opens an additional independent terminal; any number can run at
  once, and they all see the same container and tmux sessions.
- Verified in a live container: a tmux session created by one exec was still
  alive after the creating terminal exited, two concurrent exec shells ran at
  the same time, and re-invoking `agent` did not start a second Gemini process.

Boundary, stated honestly: tmux survives a closed terminal or a network drop,
not a container restart. A restart kills every process in the container. The
per-student volume survives, so the next `agent` or `app` call starts a fresh
session with the same credentials, settings and chat history. The app comes
back with `app 7`; the agent comes back with `agent 7` and can `/resume` an
earlier chat. No process-level session can survive a container restart without
checkpoint/restore, which this pool does not use.

## 7. Persistence and automatic re-login

The named volume is the only persistent state. Measured on 2026-12-06:

- Chat markers, a fake credential file and a session JSON written inside
  student 1's volume were still present after the container was removed with
  `docker rm -f` and recreated from the same image and volume.
- Student 2's volume did not contain any of student 1's markers.
- A marker written outside the volume (in the container home) did not survive,
  and was not visible to the other student.
- After `docker restart`, the tmux sessions were gone but the volume marker was
  still there; `app 1` relaunched the app and the mapped port served again.

Reopening the agent reads `oauth_creds.json` and `google_accounts.json` from
the volume, so a student who quit the CLI (or whose container restarted) does
not need to sign in again; the CLI reloads the cached credential. That reload
path is verified in the CLI source and by the credential files persisting in
the volume, but not with a real Google account (none is available here), so a
live re-login remains unverified.

Retention: chats are pruned after 30 days by default
(`general.sessionRetention.maxAge`), longer than the event. `destroy --yes`
removes volumes and credentials at the end, deliberately.

## 8. Isolation

Measured with `docker inspect` and live containers:

- Runs as `vscode` (uid 1000), `Memory=536870912`, `MemorySwap=536870912`
  (swap disabled), `Pids=256`, `Privileged=false`, `Network=bridge`,
  `no-new-privileges` set.
- `/var/run/docker.sock` is absent, and the only mounts are the student's
  workspace and volume.
- This is process and filesystem isolation, not a VM. Containers share the
  kernel and the host's public IP. Do not put organizer answer-key or
  ground-truth material on a path a student workspace mounts.
- The bridge lets a container reach host services listening on the bridge
  gateway or on all interfaces. Keep PostgreSQL and ground-truth or admin-only
  services bound to `127.0.0.1`, and do not publish organizer-only ports.
- `no-new-privileges` also blocks `sudo` inside the container. That is
  intentional: install app dependencies into the workspace (`npm install`, or a
  Python venv), not with root.

## 9. RAM budget (measured)

Measured with the real CLI running in every container (idle at the
authorization prompt), `docker stats --no-stream`, 512 MiB cap per container.
Host `MemTotal` is 31,493 MiB (the nominal 32 GB budget).

| Containers | Total MiB | Average MiB | Max MiB |
|---|---|---|---|
| 1 | 298 | 298 | 298 |
| 5 | 1,450 | 290 | 292 |
| 10 | 2,900 | 290 | 293 |

Extrapolation to 35 students (linearity is supported by the flat average):

| Basis | 35-container figure | Headroom against 31,493 MiB host |
|---|---|---|
| Measured average, 290 MiB | 10,150 MiB (about 9.9 GiB) | about 21,343 MiB |
| Measured maximum, 293 MiB | 10,255 MiB (about 10.0 GiB) | about 21,238 MiB |
| Hard cap, 512 MiB | 17,920 MiB (17.5 GiB) | about 13,573 MiB |

It fits with headroom. Even the worst case allowed by the caps leaves more than
13 GiB for the host OS, browser, organizer apps and the platform stack, and the
measured case leaves about 21 GiB. The caps bound 35 students to 17.5 GiB no
matter what one session does.

Reductions if the budget were tighter (none are needed here): lower
`AGENT_MEMORY_LIMIT` to `384m` (the highest reading was 293 MiB, so 384m is the
practical floor with little margin), run fewer concurrent sessions, and keep the
shared image layers. There is no per-container model server, so there is no
model memory to cut.

Caveat: this is the idle authorization-prompt footprint. An active
conversation with a large context uses more, which is what the cap bounds.
Memory during a real model call is unverified.

## 10. Verification status

Verified on 2026-12-06 (run, not assumed):

- Image builds; Gemini CLI 0.72.0 and tmux run in it.
- `docker stats` at 1, 5 and 10 containers, table above.
- Both app variants serve simultaneously from separate containers on unique
  host ports: student 1 Node app HTTP 200 on 41000, student 2 FastAPI app HTTP
  200 on 42001 (venv in the workspace), host listeners on `0.0.0.0`.
- Manual sign-in flow reached the OAuth URL plus authorization-code prompt
  inside a container with bridge networking and no published OAuth port.
- Browser suppression: no `DISPLAY`, no X11 socket, no `xdg-open`,
  `BROWSER=/bin/true`, `NO_BROWSER=true`.
- tmux survives the creating terminal, multiple terminals run concurrently,
  re-invoking the agent does not duplicate it.
- Volume persistence across container removal and recreation; no cross-student
  visibility; per-container home and `/tmp`.
- No docker socket, no host network, memory cap applied, runs as uid 1000.
- Different link-local MACs, identical public egress IP.

Unverified:

- Completing sign-in and a model call with a real Google account, and
  automatic re-login from cached credentials.
- Memory during an active model response.
- A real 35-container simultaneous run; the figure is an extrapolation.
- Reachability from a second physical laptop; verified only from the host
  itself and on the host listeners.
- Provider rate-limit or anti-abuse behavior for many accounts behind one IP.
- Whether a free individual Gemini CLI allowance exists for a given student
  on event day; see `docs/CODESPACE_PARTICIPANT_GUIDE.md` section 4.

## 11. Event-day checklist

1. Build the image on the laptop before the event and keep it local.
2. Record the roster mapping student -> number.
3. Confirm the LAN IP (`ports`) and the firewall range.
4. Put each team's challenge tree in their workspace before the round.
5. Start only as many containers as teams present, then start the rest.
6. Sign in students in small batches with separate browser profiles.
7. Run `measure` once on the event laptop to confirm the numbers on that
   hardware.
8. At the end, collect logs, then `destroy --yes` to remove credentials and
   chat history.
