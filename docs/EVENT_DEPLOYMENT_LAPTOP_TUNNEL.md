Status: current event deployment as of 2026-12-06. Describes the single-laptop Docker Compose stack (`bughunt-event`), Cloudflare quick tunnels and the Cloudflare Pages frontend. The topology, ports and six worker replicas were checked against the running stack; the 30-participant capacity sizing is a configuration decision, not a measured load-test result (`docs/LOAD_TEST_REPORT.md` remains UNRUN), and the TLS quirk in section 9 is observed but not root-caused. This is an operator document: it contains no secrets and no live tunnel URLs.

# Event deployment: one laptop, Docker Compose, Cloudflare tunnels

This is the deployment actually used for the Fall Back event on 2026-12-06. It
coexists with a normal development stack on the same laptop. The permanent
hosting path (OCI VM, systemd or Compose, named tunnel) stays documented in
`docs/DEPLOYMENT_RUNBOOK.md` and `docs/DEPLOY_FROM_SCRATCH_CLOUDFLARE.md`; it is
not what the event currently runs on.

## 1. Topology

```text
Participant browser
  -> Cloudflare Pages project fallback-sdc (static SPA + Pages Functions)
     -> BACKEND_ORIGIN (API quick tunnel)
        -> 127.0.0.1:18100  participant API container
  -> or participant nginx quick tunnel
        -> 127.0.0.1:15173  participant nginx -> api:8100 (compose network)

Staff browser
  -> staff nginx quick tunnel
        -> 127.0.0.1:15174  staff nginx -> staff-api:8101 (compose network only)

Docker Compose project bughunt-event (one laptop)
  postgres        internal only
  staff-api       internal only, no published host port
  api             127.0.0.1:18100 -> container 8100
  frontend        127.0.0.1:15173 -> container 80
  staff-frontend  127.0.0.1:15174 -> container 80
  worker x6       no HTTP host port, 512 MiB each
```

The containers still listen on their normal internal ports (`api` 8100,
`staff-api` 8101, nginx 80). Only the host port mapping changes, which is what
lets the event stack and the development stack run at the same time.

## 2. Port map

| Surface | Event stack (`bughunt-event`) | Development stack | Notes |
| --- | --- | --- | --- |
| Participant API | `127.0.0.1:18100` | `127.0.0.1:8100` | Host port maps to container port 8100 |
| Participant SPA (nginx) | `127.0.0.1:15173` | `127.0.0.1:5173` (Vite) or nginx | Serves `dist/participant` |
| Staff SPA (nginx) | `127.0.0.1:15174` | `127.0.0.1:5174` | Serves `dist/staff` |
| Staff API | internal only | `127.0.0.1:8101` (dev loopback) | Never publish the staff API on the event stack |
| PostgreSQL | internal only | `127.0.0.1:5434` | Event database is the durable event state |
| Evaluator worker | 6 replicas, no host port | 1 service, scale as needed | See section 3 |

Both stacks can run at once. Confirm with `docker compose ls` (project
`bughunt-event`) and `docker ps --format '{{.Names}}\t{{.Ports}}'`.

## 3. Compose layout and capacity decision

The event stack is the same three-process backend model as the runbook:
`api` (participant, `app_api`, no GT credential), `staff-api` (`admin_api` +
`gt_author`, internal only) and `worker` (`evaluator_worker.py`,
`evaluator_app` + `gt_reader`), plus `postgres`, the one-shot `db-init`, and
the two nginx frontends.

Capacity decision for 30 concurrent participants:

- **Six evaluator worker replicas at 512 MiB each.** The laptop has 24 cores
  and roughly 15 GiB available to Docker. Worker leader election uses a
  PostgreSQL advisory lock, so only one replica runs the singleton deadline
  scan; the others claim evaluation jobs in parallel.
- This is a sizing decision, not a measured result. Keep the 50-user load-test
  claim provisional until `docs/LOAD_TEST_REPORT.md` has real numbers.

The event uses a local compose override (not committed, because it carries
event secrets) for the alternate ports, `--scale worker=6`, the 512 MiB memory
limit and the staff-api JWT shim in section 8. Start it with the normal compose
command plus the override, for example:

```bash
docker compose -p bughunt-event -f docker-compose.yml -f <local-override>.yml up -d
docker compose -p bughunt-event ps
```

Do not stop the development stack or the event stack while diagnosing; both
are independent projects.

## 4. Session policy for the event

Set in the event environment file (values are configuration, not secrets):

| Variable | Event value | Meaning |
| --- | --- | --- |
| `ACCESS_TOKEN_TTL_S` | `600` | Access token lives 10 minutes |
| `REFRESH_TOKEN_TTL_S` | `86400` | Refresh token lives 24 hours |
| `MAX_SESSIONS_PER_USER` | `10` | A participant may hold 10 sessions |
| `COOKIE_DOMAIN` | set for the event origin | Value lives in the event env file, never in git |

`COOKIE_DOMAIN` must domain-match the hostname the browser actually uses.
Cookies ignore ports, and one `COOKIE_DOMAIN` cannot span unrelated
registrable domains (for example `pages.dev` and `trycloudflare.com`). Verify a
real login from every public origin after changing it; if the browser drops
the cookie, serve that surface from the primary origin only. A refresh cookie
that the browser rejects looks like a 401 on refresh, not a server error.

## 5. Public frontends

Two frontend paths are in use:

1. **Cloudflare Pages project `fallback-sdc`.** Live at
   `https://fallback-sdc-6v0.pages.dev` (Cloudflare appended `-6v0` to the
   project name; plain `fallback-sdc.pages.dev` is not assigned). The project
   deploys `frontend/dist/participant` and the Pages Functions
   `frontend/functions/v1/[[path]].ts` and `frontend/functions/health.ts`,
   which proxy `/v1` and `/health` to `BACKEND_ORIGIN`.
2. **Local nginx frontends exposed through Cloudflare quick tunnels.**
   Participant SPA at `127.0.0.1:15173`, staff SPA at `127.0.0.1:15174`. The
   staff tunnel is for organizers only; keep its URL private.

The Pages URL is the one public URL that can be written down. Quick tunnel
URLs cannot: they change on every restart.

## 6. Quick tunnels (current setup, no domain)

No domain is owned, so a named tunnel is not possible yet. Use Cloudflare
quick tunnels, which are ephemeral and need no account or DNS:

```bash
# one process per surface, each prints its own https://<random>.trycloudflare.com URL
cloudflared tunnel --url http://127.0.0.1:18100   # participant API
cloudflared tunnel --url http://127.0.0.1:15173   # participant SPA
cloudflared tunnel --url http://127.0.0.1:15174   # staff SPA
```

Rules for quick tunnels:

- The URL is ephemeral. A restart, a network drop or a laptop reboot gives a
  new hostname. Never commit a `trycloudflare.com` URL as a permanent fact and
  never paste one into a document as the event address.
- Read the current URL from the running `cloudflared` process output, not from
  a stale note. Keep that output in a local, untracked log.
- When the API tunnel URL changes, update the Pages secret `BACKEND_ORIGIN`
  (section 7) and every origin in the backend `FRONTEND_ORIGIN` allow-list,
  then restart or recreate the affected services.
- Quick tunnels are unauthenticated. Treat every URL as public and do not put
  the staff tunnel anywhere participants can see it.

## 7. Pages deployment commands

Run from `frontend/` with `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`
set in the shell (never committed):

```bash
npm ci
npm run build:participant

npx wrangler pages project create fallback-sdc --production-branch=main
printf '%s' "$BACKEND_ORIGIN" | npx wrangler pages secret put BACKEND_ORIGIN --project-name fallback-sdc
npx wrangler pages deploy dist/participant --project-name fallback-sdc --branch=main
```

`BACKEND_ORIGIN` is the current API origin: the API quick tunnel URL today,
and `https://api.sdchackathon.<your-domain>` once a named tunnel exists.
After changing the Pages secret, check `https://fallback-sdc-6v0.pages.dev/health`;
if the Pages Function still uses the old origin, redeploy the project.

The GitHub Actions workflow `.github/workflows/deploy-pages.yml` deploys the
same project on pushes to `main`. It reads `BACKEND_ORIGIN` from the
repository or environment variable `vars.BACKEND_ORIGIN` and skips the secret
update when that variable is unset, so an ephemeral tunnel URL is never
hardcoded in the workflow.

## 8. Staff-api JWT shim (known workaround)

`staff-api` is supposed to receive only `JWT_SECRET_STAFF`, never the
participant `JWT_SECRET`. `validate_production_config` in
`backend/app/config.py` checks the participant `jwt_secret` dev sentinel for
every process, so a staff process without a non-sentinel `JWT_SECRET` fails
validation at boot. (`_validate_production_jwt_secret` already exempts the
staff and evaluator processes via the process marker; the shared gate does
not.)

The event compose override therefore injects an **unused, random,
non-sentinel `JWT_SECRET`** into `staff-api` only. The staff process does not
use it to sign or verify staff tokens; `JWT_SECRET_STAFF` remains the staff
signing root. Do not reuse the participant secret value for this shim.

The proper fix is per-process validation: validate `JWT_SECRET` only for the
participant API and `JWT_SECRET_STAFF` only for the staff API. That change is
pending; until it lands, record the shim in the event notes and remove it
after the fix.

## 9. Network and TLS notes

- **Local-network TLS quirk.** From this laptop, some Cloudflare anycast IPs
  reset TLS connections even when the site is healthy. The same URL can work
  from a phone on cellular. Treat a local `curl` reset as inconclusive: verify
  from cellular before changing tunnel or origin configuration. Root cause
  unverified.
- Verify the public path from a device that is not the laptop: load the Pages
  URL, sign in, and confirm `POST /v1/auth/refresh` succeeds.
- A browser error on a `trycloudflare.com` page usually means the tunnel
  process restarted and the URL is stale, not that the backend is down.

## 10. Path to a permanent named tunnel

Once a domain is registered in Cloudflare, replace the quick tunnels with a
named tunnel. Planned tunnel name: `sdchackathon`.

```bash
cloudflared tunnel login
cloudflared tunnel create sdchackathon          # prints the tunnel ID
cloudflared tunnel route dns sdchackathon api.sdchackathon.<your-domain>
cloudflared tunnel route dns sdchackathon app.sdchackathon.<your-domain>
cloudflared tunnel route dns sdchackathon staff.sdchackathon.<your-domain>
```

`cloudflared tunnel route dns` creates the CNAME
`<tunnel-id>.cfargotunnel.com` for each hostname. Alternative ingress config
(`~/.cloudflared/config.yml`, credentials file never committed):

```yaml
tunnel: <TUNNEL_ID>
credentials-file: /home/<user>/.cloudflared/<TUNNEL_ID>.json
ingress:
  - hostname: api.sdchackathon.<your-domain>
    service: http://127.0.0.1:18100
  - hostname: app.sdchackathon.<your-domain>
    service: http://127.0.0.1:15173
  - hostname: staff.sdchackathon.<your-domain>
    service: http://127.0.0.1:15174
  - service: http_status:404
```

With a named tunnel, `BACKEND_ORIGIN` becomes the stable API hostname, the
Pages project can get a custom domain, and `staff.sdchackathon.<your-domain>`
should sit behind Cloudflare Access. Until then, the quick tunnel setup above
is the whole public exposure.

## 11. Event-day checklist

1. Confirm both stacks are up and the event ports answer:
   `curl -sS http://127.0.0.1:18100/health`,
   `curl -sS http://127.0.0.1:15173/health`,
   `curl -sS http://127.0.0.1:15174/health`.
2. Confirm six workers: `docker ps --filter name=bughunt-event-worker`.
3. Start the three quick tunnels and record their URLs in the local event
   notes only.
4. Update the Pages secret `BACKEND_ORIGIN` to the current API tunnel URL and
   redeploy if needed.
5. Set `FRONTEND_ORIGIN` to every origin actually in use (Pages URL, both
   nginx tunnel URLs, localhost for organizer testing) and recreate `api`.
6. Log in from a phone on cellular to each public surface.
7. **Remove or rotate the development seed before real participants join.**
   The dev seed was loaded into the event database for testing, so the demo
   accounts are currently valid. Real event accounts must be created through
   the admin flow and all dev passwords and signing secrets rotated. See
   `docs/DEV_ACCESS_AND_ENDPOINTS.md` section 5.
8. Keep the staff tunnel and organizer credentials off the participant
   network and out of public chat.

## 12. Security rules

- Never commit `JWT_SECRET`, `JWT_SECRET_STAFF`, `VERIFICATION_SECRET`,
  database passwords, Cloudflare API tokens, tunnel credentials JSON or live
  tunnel URLs.
- Tunnel credentials live under `~/.cloudflared/` on the laptop, never in the
  repository.
- The event compose override carries secrets. Keep it untracked and
  root-readable only.
- Rotate every development secret before the real event. The seeded demo
  accounts in `docs/DEV_ACCESS_AND_ENDPOINTS.md` are dev-only.
- The staff API stays internal. Only the staff nginx gets a tunnel, and that
  tunnel URL is organizer-only.
