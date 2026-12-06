# Local multi-student agent pool (organizer laptop)

Status: organizer-facing deployment guide, implemented and measured on
2026-12-06 on a 24-core Linux host with about 30 GiB RAM and Docker 29. The
35-student figures are an extrapolation from real 1, 5 and 10 container
measurements, not a 35-container run (see section 7). The event AI policy is
unchanged: this pool is an optional, organizer-gated capability, and using it
for scored work still requires the recorded decision described in
`docs/CODESPACE_PARTICIPANT_GUIDE.md` section 6.

Deployment model: the owner direction is that the agent containers run locally
on one organizer laptop for 35 students, not in cloud Codespaces. The
Codespace definition in each challenge tree remains an optional alternative
for a team that wants a browser workspace; the local pool is documented here.

Implementation:
`scripts/agent_pool/agent_pool.sh` (lifecycle, sign-in, measurement) and
`scripts/agent_pool/Dockerfile` (one read-only image).

## 1. Topology

- One image (`bughunt-agent:local`) built from the same Node 22 devcontainer
  base as the participant Codespace, with `@google/gemini-cli@0.72.0` pinned.
  Image layers are read-only and shared by all containers; they are not
  per-student memory.
- Per student, one long-lived container with:
  - a named volume `bughunt-agent-state-NN` mounted at `/home/node/.gemini`
    (settings, OAuth credential, chat sessions, checkpoints, shell history),
  - a workspace bind mount `$AGENT_WORKSPACES_ROOT/student-NN` at `/workspace`,
  - its own home directory, its own `/tmp` tmpfs, its own network namespace,
  - a hard memory cap (`512m` default), one CPU, 256 pids,
    `no-new-privileges`, and no container-runtime socket.
- There is no database server and no shared database file. Gemini CLI state is
  JSON plus session files under `/home/node/.gemini`, observed after a real run
  as `settings.json`, `state.json`, `projects.json`, `history/` and
  `tmp/<project>/chats/`.

## 2. Commands

```bash
# Build the shared image once.
scripts/agent_pool/agent_pool.sh build

# Start 35 containers (default) or a smaller count.
scripts/agent_pool/agent_pool.sh start
scripts/agent_pool/agent_pool.sh start 5

# Give student 7 a terminal, sign in, or start the agent.
scripts/agent_pool/agent_pool.sh shell 7
scripts/agent_pool/agent_pool.sh signin 7
scripts/agent_pool/agent_pool.sh agent 7

# Status and measured memory.
scripts/agent_pool/agent_pool.sh status
scripts/agent_pool/agent_pool.sh measure 1 5 10

# Stop containers but keep every student's volume.
scripts/agent_pool/agent_pool.sh stop

# End of event: remove containers AND student volumes (requires --yes).
scripts/agent_pool/agent_pool.sh destroy --yes
```

Student numbers are 1-based. Keep a roster mapping student -> number for the
event and never reassign a number to another person: the volume with that
number holds the previous student's credential and chat history.

## 3. Many accounts on one host and network

What providers can actually see:

- MAC addresses are link-local and never reach a remote auth server. Measured:
  two containers had different interface MACs
  (`5a:f0:8a:6c:78:a3` and `62:7d:2f:a2:6a:9a`), and neither is sent to Google.
- The shared signal is the public egress IP. Measured: both containers
  reported the same public IP (equal SHA-256 prefix `9de5b25d293b`), because
  the host NATs them. The address itself is deliberately not recorded here.
- Everything else (account, OAuth client, user agent) is per student.

Realistic risks:

- Per-IP rate limiting or anti-abuse heuristics at the provider. Many accounts
  signing in and calling the API from one IP can be throttled or challenged
  even when each account is well within its own quota. This is a provider
  behavior, not a competition rule, and the event cannot guarantee otherwise.
- Simultaneous OAuth logins in one browser. If two students use the same
  browser profile, the second sign-in can silently replace the first account,
  and a student can paste a code into the wrong container.
- Accidental credential sharing if a volume is reused or copied. Copying
  `oauth_creds.json` or `google_accounts.json` between students would merge
  their identities and is forbidden.
- Autologin across students. The CLI loads cached credentials from
  `~/.gemini` at startup, so a signed-in container logs in automatically on
  restart. That is convenient only because the volume is per student: if a
  volume were handed to another student, the CLI would silently resume the
  previous student's account. Treat the roster mapping as immutable and
  destroy volumes at the end of the event.
- Quota confusion. Quota is per account, but IP-level throttling is shared, so
  one heavy session can slow everyone.

Mitigations:

- Per-student named volume, one account per volume, never copy credential
  files. `destroy --yes` at the end of the event clears them.
- Staggered sign-in: sign in a few students at a time, complete each one, then
  move on. Do not start 35 browser flows at once.
- Use the manual authorization flow, which needs no inbound callback and works
  inside a bridge-networked container. Set `NO_BROWSER=true` (the image does)
  and the CLI prints a URL and asks for the authorization code. Verified
  interactively in a container on 2026-12-06: the URL uses
  `redirect_uri=https://codeassist.google.com/authcode` and the prompt reads
  `Enter the authorization code:`.
- One browser profile or incognito window per student for the sign-in step,
  closed afterwards. Never share a logged-in profile.
- Do not create Google accounts or automate sign-in for students. Each student
  uses their own account and accepts Google's terms themselves.
- Watch for provider errors and back off; do not retry aggressively from the
  same IP.

## 4. Persistence per student

The named volume is the only persistent state. Measured on 2026-12-06:

- A marker chat file, a fake credential file and a session JSON written inside
  student 1's volume were still present after the container was removed with
  `docker rm -f` and recreated from the same image and volume.
- Student 2's fresh volume did not contain any of student 1's markers; it had
  its own independent CLI state.
- A marker written outside the volume (in `/home/node`) did not survive and was
  not visible to the other student, because the container home is per-container.

Retention: Gemini CLI prunes old chats by default
(`general.sessionRetention.maxAge` defaults to 30 days), so an event volume
will usually hold the whole event. At the end of the event, `destroy --yes`
removes the volumes; do this deliberately, since it also removes credentials.

## 5. Isolation

Measured with `docker inspect` and live containers:

- `Memory=536870912`, `MemorySwap=536870912` (swap disabled for the container),
  `Pids=256`, `Privileged=false`, `Network=bridge`.
- `/var/run/docker.sock` is absent inside the container, and no host path other
  than that student's workspace and volume is mounted.
- Containers share the kernel and the host's public IP. This is process and
  filesystem isolation, not a virtual machine boundary. Do not run the
  organizer's answer key or ground-truth material on the same host path that a
  student workspace mounts.
- The default bridge still lets a container reach host services that listen on
  the bridge gateway (`172.17.0.1`) or on all interfaces. Keep PostgreSQL and
  any ground-truth or admin-only service bound to `127.0.0.1`, and do not
  publish organizer-only ports on the LAN interface. Participant-facing
  services are reachable by participants anyway, so they need their normal
  token authorization, not network hiding.

## 6. RAM budget (measured)

Measured with the real CLI running in every container (idle at the
authorization prompt), `docker stats --no-stream`, 512 MiB cap per container.
Host `MemTotal` is 31,493 MiB (the nominal 32 GB budget).

| Containers | Total MiB | Average MiB | Max MiB |
|---|---|---|---|
| 1 | 288 | 288 | 288 |
| 5 | 1,454 | 290 | 294 |
| 10 | 2,920 | 292 | 312 |

Extrapolation to 35 students (linearity is supported by the flat average):

| Basis | 35-container figure | Headroom against 31,493 MiB host |
|---|---|---|
| Measured average, 292 MiB | 10,220 MiB (about 10.0 GiB) | about 21,273 MiB |
| Measured maximum, 312 MiB | 10,920 MiB (about 10.7 GiB) | about 20,573 MiB |
| Hard cap, 512 MiB | 17,920 MiB (17.5 GiB) | about 13,573 MiB |

It fits with headroom. Even the worst case allowed by the caps leaves more than
13 GiB for the host OS, the browser, the organizer's open apps and the platform
stack, and the measured case leaves about 20 GiB. The caps matter: they bound
35 students to 17.5 GiB no matter what a single session does, and one container
hitting its cap cannot take the others down.

Reductions if the budget were tighter (none are needed at 512 MiB, listed for
reuse on a 16 GB laptop): lower `AGENT_MEMORY_LIMIT` to `384m` (the highest
per-container reading was 312 MiB, so 384m is the practical floor with little
margin), run fewer concurrent sessions, and keep the shared image layers and the
single read-only image. There is no per-container model server, so there is no
model memory to cut.

Caveat: the measurement is the idle authorization-prompt footprint of the CLI.
An active conversation with a large context will use more, which is exactly
what the cap exists to bound. Memory under a real model call is unverified
(section 7).

## 7. Verification status

Verified on 2026-12-06 (run, not assumed):

- Image builds; Gemini CLI 0.72.0 runs in it.
- `docker stats` at 1, 5 and 10 containers, table above.
- Manual sign-in flow reached the URL plus authorization-code prompt inside a
  container with bridge networking and no published port.
- Volume persistence across container removal and recreation; no cross-student
  visibility; per-container home and `/tmp`.
- No docker socket, no host network, memory cap applied.
- Different link-local MACs, identical public egress IP.

Unverified:

- Completing sign-in and a model call with a real Google account (no account
  is available here).
- Memory during an active model response.
- A real 35-container simultaneous run; the figure is an extrapolation.
- Provider rate-limit or anti-abuse behavior for many accounts behind one IP.
- Whether a free individual Gemini CLI allowance exists for a given student's
  account on event day; see `docs/CODESPACE_PARTICIPANT_GUIDE.md` section 4.

## 8. Event-day checklist

1. Build the image on the laptop before the event and keep it local.
2. Record the roster mapping student -> number.
3. Start only as many containers as teams present, then `start` the rest.
4. Sign in students in small batches with separate browser profiles.
5. Run `measure` once on the event laptop to confirm the numbers on that
   hardware before the round.
6. At the end, collect logs, then `destroy --yes` to remove credentials and
   chat history.
