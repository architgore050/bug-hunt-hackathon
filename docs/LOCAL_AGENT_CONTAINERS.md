# Local agent containers (35 students, one organizer laptop)

Status: deployment runbook as of 2026-12-06. English only; unverified claims
are marked "unverified". This supersedes the cloud Codespace as the deployment
model. The Codespace files remain an optional practice path (see
`docs/CODESPACE_AIDER_GUIDE.md`).

## What this is

35 per-student Aider containers running on the organizer's laptop, plus a
non-root SSH server per container so each student connects from their own
device on the venue LAN. Every student gets their own container, home volume,
workspace volume, SSH key and provider API key. Nothing is shared between
students.

The orchestration lives in `deploy/local-agents/`:

| Path | Role |
| --- | --- |
| `launch.sh` | Build images, create volumes, inject keys, seed workspaces, start containers |
| `stop.sh` | Stop, remove or purge containers |
| `Dockerfile` | The Aider image plus non-root `openssh-server` and `tmux` |
| `sshd_config` | Key-only, no root, no PAM, `AllowUsers node` |
| `entrypoint.sh` | Idempotent first-boot: home skeleton, host key, workspace deps, `sshd -D` |
| `students/` | Generated per-student keypairs (gitignored, never commit) |

## Quick start

```bash
# one-time per laptop
docker build -t marina-aider:local challenge-app/.devcontainer
docker build -t marina-agent-local deploy/local-agents

# start 35 students: SSH 2201-2235, app 4201-4235
deploy/local-agents/launch.sh --students 35

# give student N the private key deploy/local-agents/students/N/id_ed25519
# and the host IP; they connect with:
ssh -i id_ed25519 -p 2201 node@<organizer-laptop-ip>

# inside the container:
agent        # durable Aider session (tmux)
app-start    # run the challenge app and print its URL
ports        # this student's ports and app URL
```

The workspace defaults to `challenge-app-injected/` when it exists (the
generated participant tree), otherwise `challenge-app/`. Use `--workspace` to
choose explicitly. `launch.sh` installs the workspace dependencies once on the
host so 35 containers do not each hit the registry.

## Port map

Every student gets two unique host ports on the organizer laptop:

| Port | Formula | Default range | Purpose |
| --- | --- | --- | --- |
| SSH | `--base-port + n` | 2201-2235 | `ssh -p <port> node@<host>` |
| App | `--base-app-port + n` | 4201-4235 | `http://<host>:<port>/` in the student's browser |

`launch.sh` prints the full table (`student`, `ssh`, app URL) after it starts,
and each container knows its own numbers: the `ports` command prints them and
`app-url` prints just the URL. The app listens on 4173 inside every container;
only the host side is unique, so 35 students can run it at the same time with
no collision. The challenge app uses relative URLs throughout, so it works
unchanged behind any mapped port; `app-start` binds it to `0.0.0.0` (the app's
own default is `127.0.0.1`, which a host port mapping cannot reach).

The app ports are reachable by anyone on the venue LAN, like the SSH ports.
The app has its own login; treat that as the boundary and keep the laptop on
the event network only. `--bind` restricts both mappings to one interface.

## Durable sessions and multiple terminals

- `agent` runs Aider inside a tmux session named `agent` in the container.
  Closing the terminal or losing the SSH connection does not stop it;
  re-running `agent` reattaches to the same process (verified by PID).
- Multiple terminals are fine: every SSH connection is independent, and
  `tmux new-window` (or `Ctrl-b c`) inside the agent session adds more windows.
  The app has its own tmux session (`app`), started by `app-start`.
- If the agent exits, the session ends. Re-running `agent` starts a new one
  from the cached key in the home volume and, when
  `/workspaces/.aider.chat.history.md` exists, with `--restore-chat-history`:
  no re-login, previous context restored.
- After a container restart the live tmux server is gone, but the entrypoint
  restores the agent session when a key exists (verified: the aider process
  comes back with `--restore-chat-history`). Credentials, chat history and
  workspaces live in the volumes, so a restart never requires a re-login.

## No browser on the organizer host

Students open URLs in their own browser on their own laptop. Nothing in the
container may launch a browser on the organizer's machine:

- `BROWSER=true` and `NO_BROWSER=1` are set in the image environment and in
  `/etc/profile.d/00-marina.sh` and `/etc/bash.bashrc` (Docker `ENV` alone does
  not reach sshd sessions).
- `xdg-open` and `www-browser` are not installed, and `DISPLAY` is unset.
- Verified: Python's `webbrowser` resolves to the no-op command `true`
  (`browser: true ['%s']`), so a URL open attempt executes `true`, never a
  browser.
- The only provider authentication path is `setup-aider-key.sh`, which reads
  an API key from the terminal. For any tool that does use OAuth, use a
  device-code flow so the authorization page opens on the student's device.

## Isolation model

- **Container per student**, from one shared read-only image. Image layers are
  shared by the kernel page cache, so 35 containers do not cost 35 images.
- **No shared home**: each container mounts `marina-agent-<n>-home` at
  `/home/node`. Aider config, SSH host key and authorized keys live there.
- **No shared workspace**: each container mounts `marina-agent-<n>-work` at
  `/workspaces`, seeded from the challenge tree.
- **No shared database file or socket**: there is no shared SQLite file and no
  shared Docker socket in any student container. Aider's history files land in
  that student's workspace volume.
- **No container-to-container traffic**: all containers sit on the
  `marina-agents` bridge created with `com.docker.network.bridge.enable_icc=false`.
  They can reach the model provider, not each other.
- **Least privilege**: `--cap-drop ALL`, `--security-opt no-new-privileges`,
  `--pids-limit 256`, a per-container memory and CPU cap. `sshd` runs as the
  unprivileged `node` user, so it can only authenticate as that user.
- **Per-student SSH keypair**: generated once under `deploy/local-agents/students/<n>/`.
  A key for student 1 is rejected by student 2's container (verified).

## Persistence

| State | Where | Survives restart | Survives `--purge` |
| --- | --- | --- | --- |
| Aider config and provider key | `marina-agent-<n>-home:~/.config/aider` | yes | no |
| Aider chat history and caches | `marina-agent-<n>-work:.aider*` | yes | no |
| SSH host key and authorized keys | `marina-agent-<n>-home:~/.ssh` | yes | no |
| Code edits | `marina-agent-<n>-work` | yes | no |

`stop.sh` stops containers and keeps everything. `--remove` deletes the
containers and keeps the volumes. `--purge` destroys both (it asks first).
Chats survive restarts and image rebuilds because they live in the volume, not
in the container layer.

## Credentials and the shared public IP

All 35 students share one host and one public IP. That matters because:

- **MAC addresses are link-local.** They identify a device only on the same
  L2 segment; a remote auth server never sees them. The shared signal
  providers actually see is the single public IP, plus TLS fingerprints,
  user agents and timing.
- **Rate limits are often per-IP as well as per-key.** 35 separate free-tier
  keys can still exhaust an IP-level quota.
- **Anti-abuse systems may flag 35 accounts** signing in from one IP in a
  short window: CAPTCHAs, temporary blocks, or account review.
- **Simultaneous OAuth logins for different accounts** on one device can
  cross-contaminate sessions when a browser profile is shared ("Continue as"
  picks the last account).

Mitigations:

1. **Per-student credential volumes, never a shared store.** Each student's
   key lives only in their home volume. No shared `~/.config`, no copied key
   files, no shared browser profile.
2. **Use API keys, not browser OAuth, on the shared host.** If a provider
   requires OAuth, use a **device-code flow** so the student authorizes from
   their own phone or laptop, not from a browser on the organizer laptop.
3. **Stagger sign-in and key creation** across a pre-event window. Do not run
   35 OAuth flows in the same minute.
4. **Spread across providers** if per-IP limits bite (Gemini, OpenRouter,
   DeepSeek free tiers), and keep a documented fallback.
5. **Handle 429s with backoff**, and tell students the retry policy.
6. **One OS user or browser profile per student** if a shared browser is ever
   used; sign out after each use; disable password managers and autofill on
   shared profiles.
7. **No SSH agent forwarding** between students. The container SSH config
   disables agent forwarding and keeps TCP forwarding only for the app port.

Aider itself stores no account session: the API key in the env file is the
whole credential. That keeps the multi-account story simpler than a browser
tool, as long as keys are never copied between containers.

## RAM budget

Measured on a 30 GiB Linux host with Docker 29.1.3, 24 cores, using
`docker stats --no-stream`. The measurement host is not the organizer laptop;
per-container numbers are what transfer.

Deployment image (`marina-agent-local`: sshd as `node`):

| Containers | Idle total | Active total | Active per container |
| --- | --- | --- | --- |
| 1 | 1.8 MiB | 74.6 MiB | 74.6 MiB |
| 5 | 8.8 MiB | 430.4 MiB | 86.1 MiB |
| 10 | 17.7 MiB | 1080.3 MiB | 108.0 MiB |

Active means sshd plus Aider loaded (`import aider.main`) plus the Node
challenge server. Observed per-container peak: 186.5 MiB (one container during
warmup). Idle (sshd only) is 1.77 MiB per container.

Component measurements: Aider loaded 58.5 MiB; Node challenge server 87.7 MiB
alone; both together 72-80 MiB of cgroup accounting (RSS double-counts shared
library pages; the cgroup total is authoritative).

Extrapolation to 35 containers:

| Scenario | Containers | Host OS + apps + Docker | Total | Headroom in 32 GB |
| --- | --- | --- | --- | --- |
| Typical measured (108 MiB) | 3.8 GiB | 10 GiB | 13.8 GiB | ~18 GiB |
| Conservative peak (186.5 MiB) | 6.4 GiB | 10 GiB | 16.4 GiB | ~15 GiB |
| Every container at the 512 MiB cap | 17.5 GiB | 10 GiB | 27.5 GiB | ~4.5 GiB |

The 10 GiB host allowance covers a desktop OS, a browser, an editor and
Docker Desktop's VM overhead. On Linux with Docker Engine it is lower. The
conclusion: **35 containers at a 512 MiB cap fit in 32 GB with headroom**, and
the measured usage is far below the cap. If the organizer also runs the
platform stack (Postgres, API, worker, frontend) on the same laptop, assume
2-4 GiB more; the cap-bound worst case then gets tight (~31.5 GiB), so use a
384 MiB cap (35 x 384 = 13.1 GiB) or run the platform on a second machine.

Reductions if it does not fit:

- Shared read-only image layers are already free; do not duplicate images.
- There is no per-container model server: models are remote APIs.
- Lower `--memory` (384m or 256m). The measured peak is 186.5 MiB, so 256m
  leaves little margin for `npm test` spikes.
- Run the Node challenge server only when needed instead of per container.
- Split students across two laptops (the launcher is per host).
- Use `--memory-swap` equal to `--memory` (the launcher does) so no container
  swaps the host to death.

## Verification performed

- Two containers launched, SSH login with the per-student key works, the
  challenge suite runs inside the student container (66/66 pass).
- Both containers ran the app at the same time and both host ports answered
  HTTP 200 (4401 and 4402 in the test), proving the unique port map.
- Cross-student SSH is rejected (`Permission denied (publickey)`), and
  container-to-container traffic is blocked (`enable_icc=false`).
- Agent session: survives an SSH disconnect, reattaching keeps the same aider
  PID, reopening after exit relaunches with `--restore-chat-history`, and a
  container restart restores the session from the cached key.
- Multiple terminals: two concurrent SSH sessions and a second tmux window in
  the same agent session.
- Browser: `xdg-open` and `www-browser` absent, `DISPLAY` unset, and
  `webbrowser` resolves to the no-op `true`.
- `docker stats` protocol at 1/5/10 containers for idle and active workloads
  (table above).
- `bash -n` on every launcher script.

Not verified:

- 35 containers at once on the actual organizer laptop (the host here is
  30 GiB with other workloads, so only up to 10 were measured).
- Provider free-tier limits and anti-abuse behaviour for 35 accounts behind
  one public IP; check with each provider before the event.
- A real student session over the venue LAN (SSH and the app ports were
  tested on localhost).
