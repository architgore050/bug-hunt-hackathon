# Deploy from scratch: local Docker backend + Cloudflare Pages frontend + Cloudflare Tunnel

Status: current as of 2026-12-06. The no-domain quick-tunnel plus Pages path in sections 2 and 3.1 is the CURRENT event setup; the operator record is `docs/EVENT_DEPLOYMENT_LAPTOP_TUNNEL.md`. The named-tunnel path in section 3.2 is the future permanent setup once a domain is registered. Examples use `<your-domain>`; no domain is owned today. The Pages Function proxy and the named tunnel steps were exercised live on 2026-12-04 against commit `afc5453`; the exact current Pages dashboard values must be re-checked before a deploy.

This guide is the minimal path to a public deployment of Bug Hunt CTF with:

- **Backend** (participant API, staff API, evaluator, Postgres) running locally in Docker Compose.
- **Frontend** (participant SPA) deployed to **Cloudflare Pages**.
- **Connectivity** via **Cloudflare quick tunnels** today, or a **named Cloudflare Tunnel** once a domain exists, so the browser reaches the backend over HTTPS without opening inbound ports.

The staff/admin frontend is not part of the Pages deployment. The event
exposes it through its own local nginx and a private quick tunnel; with a named
tunnel it belongs behind Cloudflare Access on a separate admin hostname.

---

## 0. Prerequisites

- Docker + Docker Compose v2 (`docker compose version` must work).
- A Cloudflare account. A domain on Cloudflare DNS is required only for the
  named-tunnel path; quick tunnels need no domain and no login.
- `cloudflared` installed locally (no sudo needed if you extract the binary to `~/.local/bin`):
  ```bash
  mkdir -p ~/.local/bin
  curl -fL --retry 8 --retry-delay 5 -o /tmp/cloudflared.deb \
    https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64.deb
  dpkg -x /tmp/cloudflared.deb /tmp/cf
  cp /tmp/cf/usr/bin/cloudflared ~/.local/bin/cloudflared
  ~/.local/bin/cloudflared --version
  ```
- Node.js + npm for the frontend build and `wrangler`.
- Disk space: the images + build cache need ~5 GB. If you are tight, prune first:
  ```bash
  rm -rf ~/.cache/uv ~/.cache/pip
  docker builder prune -af
  ```

---

## 1. Backend: local Docker Compose

From the repo root.

1. Configure secrets (copy and edit; never commit real secrets):
   ```bash
   cp .env .env.local   # or edit .env in place; it is gitignored
   ```
   Required for compose to start (dev placeholders are fine for local):
   - `POSTGRES_PASSWORD`
   - `APP_API_PASSWORD`
   - `ADMIN_API_PASSWORD`
   - `EVALUATOR_APP_PASSWORD`
   - `GT_READER_PASSWORD`
   - `GT_AUTHOR_PASSWORD`
   - `JWT_SECRET`
   - `FRONTEND_ORIGIN` (must include every public frontend origin, see section 2)
   - `STAFF_FRONTEND_ORIGIN` (compose requires it; the staff origin)

2. Build and start (retry wrapper for bad networks):
   ```bash
   export STAFF_FRONTEND_ORIGIN=http://localhost:5174
   export FRONTEND_ORIGIN="http://localhost:5173,https://<your-pages-domain>"
   for i in 1 2 3 4 5; do docker compose up --build -d && break; sleep 20; done
   docker compose ps
   ```

3. Verify:
   ```bash
   curl -sS http://127.0.0.1:8100/health
   # expect {"status":"ok","database_app":"up",...}
   ```

Notes:
- The participant API is on `127.0.0.1:8100` in the development stack. The
  event stack maps the same container port to `127.0.0.1:18100` so both can run
  at once (`docs/EVENT_DEPLOYMENT_LAPTOP_TUNNEL.md` section 2). The tunnel in
  section 3 is the intended public route.
- `db-init` runs once and exits 0; `api`, `staff-api`, `worker` restart on failure.
- If `docker compose config` complains about `STAFF_FRONTEND_ORIGIN`, export it (above) or add it to your env file.

---

## 2. Frontend: build and deploy to Cloudflare Pages

The deploy workflow (`.github/workflows/deploy-pages.yml`) deploys
`frontend/dist/participant` on every push to `main` and expects:

- repository secrets `CLOUDFLARE_API_TOKEN` (a token with the
  Cloudflare Pages:Edit permission) and `CLOUDFLARE_ACCOUNT_ID`;
- the Pages project name it deploys to is set once in the workflow
  (`PAGES_PROJECT` env, default `fallback-sdc`). Create the project with the
  same name in this section or the deploy fails closed.

The SPA is a static build plus a Pages Function that proxies `/v1/*` and `/health` to the backend, so the browser sees a single origin (the refresh cookie stays first-party and the CSRF `Origin` check passes).

> **Production prerequisites (stack review P2, REM-002 / PR #128):** the Pages
> proxy must front the **split participant backend** (participant API only,
> the REM-002 process split), **not the pre-split combined backend**. The
> combined app is removed in the current tree, but keep the check in the
> deploy review: the public proxy must never reach the staff API families.
> The staff-route blocklist in `functions/v1/[[path]].ts` is
> **defense-in-depth against misconfiguration, not permission to expose the
> staff API.**

1. Build both artifacts (participant + staff):
   ```bash
   cd frontend
   npm ci
   npm run build
   # outputs: dist/participant (public) and dist/staff (admin, do not publish)
   ```

2. Deploy `dist/participant` to Cloudflare Pages:
   - Cloudflare dashboard -> Workers & Pages -> Create -> Pages -> Upload assets.
   - Project name: `fallback-sdc`.
   - Build output directory: `dist/participant` (if you let Pages build from Git, set build command `npm ci && npm run build:participant` and output `dist/participant`).
   - **Do NOT** add a build command that runs `build:staff`; the staff artifact must never be published.

3. Add the Pages Function proxy (this repo already contains it under `frontend/functions/`):
   - `functions/v1/[[path]].ts` proxies `/v1/*` to `BACKEND_ORIGIN`.
   - `functions/health.ts` proxies `/health`.
   - If you deploy via Git, Pages picks these up automatically. If you upload `dist/` directly, also upload the `functions/` directory at the project root (Pages Functions live at the project root, not inside `dist/`).

4. Set the environment variable in the Pages project:
   - Settings -> Environment variables -> `BACKEND_ORIGIN`. Today this is the
     current API quick tunnel URL (`https://<random>.trycloudflare.com`, see
     section 3.1); it changes whenever the tunnel restarts. With a named
     tunnel it becomes `https://api.<your-domain>`.
   - The current project is live at `https://fallback-sdc-6v0.pages.dev`
     (Cloudflare appended `-6v0`; plain `fallback-sdc.pages.dev` is not
     assigned). Add a custom domain only once you own one.

5. Update the backend CORS allow-list to include every public frontend origin:
   ```bash
   export FRONTEND_ORIGIN="http://localhost:5173,https://fallback-sdc-6v0.pages.dev,https://<participant-tunnel>.trycloudflare.com"
   docker compose up -d --force-recreate api
   docker exec bughunt-event-api-1 env | grep FRONTEND_ORIGIN
   ```
   The container name differs by compose project; use the name from
   `docker ps`. Without this, `POST /v1/auth/refresh` from a cross-origin
   frontend returns **403 `AUTH_FORBIDDEN` (Origin not allowed)**, which is the
   CSRF gate in `backend/app/deps.py::check_csrf`, not a tunnel problem.

---

## 3. Cloudflare Tunnel

### 3.1 Quick tunnels (current setup, no domain)

Quick tunnels are ephemeral, unauthenticated and need no Cloudflare login:

```bash
~/.local/bin/cloudflared tunnel --url http://127.0.0.1:18100   # participant API (event stack)
~/.local/bin/cloudflared tunnel --url http://127.0.0.1:15173   # participant SPA nginx
~/.local/bin/cloudflared tunnel --url http://127.0.0.1:15174   # staff SPA nginx
```

Each process prints its own `https://<random>.trycloudflare.com` URL. Read the
URL from the running process output, never from a stale note: a restart gives
a new hostname. Never commit a quick tunnel URL. Use the development ports
(`8100`, `5173`, `5174`) instead when tunnelling the development stack.

### 3.2 Named tunnel (future, once a domain exists)

A named tunnel gives stable hostnames (`api.<your-domain>`) instead of a random
`trycloudflare.com` URL. Planned tunnel name: `sdchackathon`.

1. Authenticate and create the tunnel:
   ```bash
   ~/.local/bin/cloudflared tunnel login
   ~/.local/bin/cloudflared tunnel create sdchackathon
   # prints ID + credentials JSON path under ~/.cloudflared/
   ```

2. Route DNS (use `--overwrite-dns` if the hostname already has a record; plain `route dns` can fail with Cloudflare error 1000 on an existing record):
   ```bash
   ~/.local/bin/cloudflared tunnel route dns --overwrite-dns sdchackathon api.<your-domain>
   ~/.local/bin/cloudflared tunnel route dns --overwrite-dns sdchackathon app.<your-domain>
   ~/.local/bin/cloudflared tunnel route dns --overwrite-dns sdchackathon staff.<your-domain>
   ```

3. Write `~/.cloudflared/config.yml` (adjust the ID/credentials path from step 1):
   ```yaml
   tunnel: <TUNNEL_ID>
   credentials-file: /home/<user>/.cloudflared/<TUNNEL_ID>.json
   ingress:
     - hostname: api.<your-domain>
       service: http://127.0.0.1:18100   # event participant API; 8100 for dev
     - hostname: app.<your-domain>
       service: http://127.0.0.1:15173   # participant SPA nginx; 5173 for dev
     - hostname: staff.<your-domain>
       service: http://127.0.0.1:15174   # staff SPA nginx; put this behind Cloudflare Access
     - service: http_status:404
   ```

4. Run it (with a retry loop for bad networks):
   ```bash
   for i in 1 2 3 4 5 6 7 8; do ~/.local/bin/cloudflared tunnel run sdchackathon; sleep 10; done
   ```

5. Verify:
   ```bash
   curl -sS https://api.<your-domain>/health   # 200
   ```

---

## 4. End-to-end verification

- `curl https://<api-origin>/health` -> 200 (tunnel -> backend).
- `curl https://<pages-domain>/health` -> 200 (Pages Function -> `BACKEND_ORIGIN` -> backend).
- `curl https://<pages-domain>/v1/...` -> same-origin API responses (no CORS/CSRF 403).
- Browser: load the Pages URL, sign in; the refresh call `POST /v1/auth/refresh` must succeed (no 403).
- Browser: load each nginx tunnel URL and sign in from that origin too.
- `docker compose ps` shows `api`, `staff-api`, `worker`, `postgres` healthy; the `cloudflared` processes are running.
- Verify from a phone on cellular as well as from the laptop. Some Cloudflare
  anycast IPs reset TLS from this laptop; that is a local-network quirk, not
  proof that the public URL is down.

---

## 5. Common failures and fixes

| Symptom | Cause | Fix |
|---|---|---|
| `POST /v1/auth/refresh` -> 403 `AUTH_FORBIDDEN` | Backend `FRONTEND_ORIGIN` does not include the frontend origin | Add the origin to `FRONTEND_ORIGIN` and recreate `api` (section 2 step 5) |
| `DNS_PROBE_POSSIBLE` on `<your-domain>` | Missing or stale DNS record | Re-run `cloudflared tunnel route dns --overwrite-dns` (section 3.2 step 2) or add the Pages custom domain |
| Cloudflare `1000 Internal server error` on `route dns` | Record already exists | Use `--overwrite-dns` |
| Tunnel URL changed | Quick tunnel restarted | Read the new URL from the process output, then update the Pages secret and `FRONTEND_ORIGIN` |
| Browser shows a Cloudflare error page on `trycloudflare.com` | Tunnel process stopped or restarted | Restart the tunnel and re-read the URL |
| `docker compose config` error about `STAFF_FRONTEND_ORIGIN` | Required variable unset | `export STAFF_FRONTEND_ORIGIN=http://localhost:5174` |
| Disk full during build | Docker cache | `docker builder prune -af` (section 0) |
| Pages Function 500 `BACKEND_ORIGIN is not set` | Env var missing in Pages | Set `BACKEND_ORIGIN` in Pages project settings (section 2 step 4) |

---

## 6. Security notes

- **Production prerequisites (stack review P2):** go live only with the split
  participant backend behind `BACKEND_ORIGIN` (REM-002 / PR #128). The
  staff-route blocklist in `functions/v1/[[path]].ts` is defense-in-depth, not
  an exposure license (see the callout in section 2).
- The participant API container holds NO GT credential by design; do not add GT-flavored env vars to the `api` service.
- The staff API stays internal. The staff nginx tunnel is organizer-only; with
  a named tunnel put the staff hostname behind Cloudflare Access.
- Keep `JWT_SECRET`, `JWT_SECRET_STAFF`, `VERIFICATION_SECRET`, role
  passwords, Cloudflare API tokens and the tunnel credentials JSON out of Git.
  The tunnel credentials file under `~/.cloudflared/` is a secret.
- Never commit a quick tunnel URL as if it were permanent. It is ephemeral.
- For a real event, set `ENVIRONMENT=production`, rotate all dev passwords and
  signing secrets, and set `COOKIE_DOMAIN` to the domain the browser actually
  uses (`.<your-domain>` only once you own one) so the refresh cookie is
  accepted across the origins in use.
