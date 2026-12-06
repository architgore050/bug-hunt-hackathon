#!/usr/bin/env python3
"""Full deployed-event rehearsal for Bug Hunt CTF (Fall Back).

This is NOT a unit/component test. It drives the *running local deployment*
(the docker-compose stack) end to end and reports, per check, whether the
connection between backend and frontend behaves as intended:

  * participant API  -- http://127.0.0.1:8100   (published compose `api`)
  * staff/admin API  -- http://127.0.0.1:5174   (staff-frontend nginx proxy;
                        the compose `staff-api` has NO published port, so the
                        staff origin is the only HTTP way in)
  * participant UI   -- http://127.0.0.1:5173
  * staff UI         -- http://127.0.0.1:5174

It seeds a FRESH 15-minute event (optional --reset), starts it from the
organizer/admin account, walks the four-level participant flow, exercises the
admin capability surface page by page, drives the evaluation pipeline,
observes a REAL wall-clock deadline auto-submit, probes the isolated execution
plane, and verifies the frontend<->backend proxy contract for every route
family. It prints PASS/FAIL per check and a final "what is off" report.

Usage (host, against the running compose stack):
  backend/.venv/bin/python scripts/full_event_rehearsal.py --reset

  # keep the seeded DB, just reconfigure the event to 15 minutes:
  backend/.venv/bin/python scripts/full_event_rehearsal.py

  # real 15-minute auto-submit wait (default) vs a shorter rehearsal window:
  backend/.venv/bin/python scripts/full_event_rehearsal.py --auto-submit-window 900
  backend/.venv/bin/python scripts/full_event_rehearsal.py --auto-submit-window 120

The script shells out to `docker exec` only for DB setup (seed reset + the
15-minute event profile). Every behavioural check is an HTTP call against the
deployed API, exactly what the SPA sends.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import httpx

BASE = "http://127.0.0.1:8100"  # participant API (published)
STAFF = "http://127.0.0.1:5174"  # staff API via staff-frontend proxy
PARTICIPANT_UI = "http://127.0.0.1:5173"
STAFF_UI = "http://127.0.0.1:5174"
PW = "Dev-only!Passw0rd!"
COMPOSE_API = "bug-hunt-hackathon-api-1"
REPO_ROOT = Path(__file__).resolve().parent.parent

# Fallback role passwords (dev compose defaults; overridable via env).
PG_PW = "dev-only-insecure-change-me"
GT_AUTHOR_PW = "gt_author_dev"
APP_API_PW = "app_api_dev"

results: list[tuple[str, bool, str]] = []
findings: list[str] = []
c: httpx.Client


def check(name: str, ok: bool, detail: str = "") -> bool:
    results.append((name, bool(ok), detail))
    print(f"  {'PASS' if ok else 'FAIL'}: {name}" + (f"  [{detail}]" if detail and not ok else ""))
    return bool(ok)


def finding(msg: str) -> None:
    findings.append(msg)
    print(f"  !! FINDING: {msg}")


def hr(title: str) -> None:
    print(f"\n== {title} ==")


# --------------------------------------------------------------------------- #
# HTTP helpers
# --------------------------------------------------------------------------- #


def login(base: str, email: str, pw: str = PW) -> str:
    deadline = time.monotonic() + 60
    while True:
        r = c.post(f"{base}/v1/auth/login", json={"email": email, "password": pw})
        if r.status_code != 429 or time.monotonic() > deadline:
            r.raise_for_status()
            return r.json()["access_token"]
        time.sleep(3)


def staff_client(email: str) -> httpx.Client:
    return httpx.Client(timeout=20, headers={"Authorization": f"Bearer {login(STAFF, email)}"})


def participant(email: str) -> httpx.Client:
    tok = login(BASE, email)
    pc = httpx.Client(timeout=20, headers={"Authorization": f"Bearer {tok}"})
    me = pc.get(f"{BASE}/v1/me").json()
    if not me.get("rules_accepted"):
        pc.post(f"{BASE}/v1/me/acceptances", json={}).raise_for_status()
    return pc


def step_up(oc: httpx.Client) -> None:
    oc.post(f"{STAFF}/v1/auth/step-up", json={"password": PW}).raise_for_status()


def req(oc: httpx.Client, method: str, path: str, *, expect=200, body=None, headers=None, base=STAFF, label=None):
    """One call recorded as a check. Returns (ok, status, json_or_text)."""
    label = label or f"{method} {path}"
    r = oc.request(method, f"{base}{path}", json=body, headers=headers or {})
    try:
        payload = r.json()
    except ValueError:
        payload = r.text
    ok = r.status_code == expect
    check(label, ok, f"[{r.status_code} vs {expect}] {str(payload)[:180]}")
    return ok, r.status_code, payload


# --------------------------------------------------------------------------- #
# Compose / DB setup helpers (shell out to docker exec)
# --------------------------------------------------------------------------- #


def compose_ps() -> bool:
    try:
        out = subprocess.run(["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True, timeout=15)
        return COMPOSE_API in out.stdout
    except (OSError, subprocess.SubprocessError):
        return False


def _container_env(key: str) -> str:
    """Read one env var from the running api container (e.g. the custom app_api password)."""
    try:
        out = subprocess.run(
            ["docker", "inspect", COMPOSE_API, "--format", "{{range .Config.Env}}{{println .}}{{end}}"],
            capture_output=True,
            text=True,
            timeout=15,
        ).stdout
        for line in out.splitlines():
            if line.startswith(key + "="):
                return line.split("=", 1)[1]
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def _app_api_password() -> str:
    """The compose app_api password (custom in .env), read from the running api container."""
    dsn = _container_env("DATABASE_URL_APP")
    if dsn:
        body = dsn.split("://", 1)[1].split("@", 1)[0]
        return body.split(":", 1)[1]
    return APP_API_PW


def _compose_network() -> str:
    try:
        out = subprocess.run(
            ["docker", "inspect", COMPOSE_API, "--format", "{{range $k,$v := .NetworkSettings.Networks}}{{$k}}{{end}}"],
            capture_output=True,
            text=True,
            timeout=15,
        ).stdout.strip()
        if out:
            return out
    except (OSError, subprocess.SubprocessError):
        pass
    return "bug-hunt-hackathon_default"


def compose_run_python(code: str) -> tuple[int, str]:
    """Run Python in a one-off backend container on the compose network with the
    full repo bind-mounted (the image alone ships only backend/+scripts/, not
    challenge-app/ or organizer/, which seed.py needs)."""
    env = {
        "PYTHONDONTWRITEBYTECODE": "1",
        "DATABASE_URL_APP": f"postgresql+psycopg://app_api:{_app_api_password()}@postgres:5432/bughunt",
        "DATABASE_URL_GT": f"postgresql+psycopg://gt_author:{GT_AUTHOR_PW}@postgres:5432/bughunt",
        "DATABASE_URL_ADMIN": f"postgresql+psycopg://pgadmin:{PG_PW}@postgres:5432/bughunt",
        # The audit chain / receipt / flag-hash key family MUST match the runtime
        # processes, or seed-written audit entries fail release-time verification.
        "VERIFICATION_SECRET": _container_env("VERIFICATION_SECRET")
        or "dev-only-verification-secret-change-me-0123456789",
    }
    cmd = [
        "docker",
        "run",
        "--rm",
        "-i",
        "--network",
        _compose_network(),
        "-v",
        f"{REPO_ROOT}:/app",
        "-w",
        "/app/backend",
    ]
    for k, v in env.items():
        cmd += ["-e", f"{k}={v}"]
    cmd += ["--entrypoint", "python", "-u", "root", "bughunt-backend:dev", "-"]
    proc = subprocess.run(cmd, input=code, capture_output=True, text=True, timeout=300)
    return proc.returncode, (proc.stdout + proc.stderr)


def clear_queue() -> bool:
    """Delete leftover jobs/outbox rows so a fresh rehearsal starts with an empty
    queue. seed.py --reset truncates domain tables but NOT app.jobs/app.outbox,
    so stale jobs from a prior run can wedge drains (observed: 60 retrying
    apply_review_outcome jobs)."""
    hr("clear stale job queue + outbox")
    code = (
        "from app.db import app_session\n"
        "from sqlalchemy import text\n"
        "with app_session() as s:\n"
        "    nj=s.execute(text('DELETE FROM app.jobs')).rowcount\n"
        "    no=s.execute(text('DELETE FROM app.outbox_events')).rowcount\n"
        "    s.commit()\n"
        "    left=s.execute(text(\"SELECT count(*) FROM app.jobs WHERE status IN ('queued','running') AND kind<>'stale-artifact cleanup'\")).scalar_one()\n"
        "    print('jobs cleared', nj, 'outbox', no, 'left', left)\n"
    )
    rc, out = compose_run_python(code)
    ok = rc == 0
    check("clear stale jobs/outbox", ok, out[-300:])
    return ok


def reset_flow() -> bool:
    """Reset participant flow + runtime state for the single seeded event.

    seed.py --reset is not idempotent on a long-lived DB (it re-inserts the
    tenant and fails on tenants_slug_key), so a rehearsal resets the runtime
    tables directly and re-inits each participant's flow (L1 available behind
    the repo lock, L2-4 locked).
    """
    hr("reset participant flow + runtime state")
    code = (
        "from app.db import app_session\n"
        "from sqlalchemy import text\n"
        "from app import flow\n"
        "TABLES=['submission_flag_results','submission_ticket_results','submission_scores',"
        "'level_ticket_results','runner_evaluations','review_items','reviews','disputes',"
        "'submission_artifacts','submissions','score_ledger_entries','leaderboard_snapshots',"
        "'award_claims','time_adjustments','team_repo_choices','assignments','level_drafts',"
        "'participant_progress','participant_pointers','jobs','outbox_events','idempotency_keys']\n"
        "with app_session() as s:\n"
        "    ev=s.execute(text('SELECT id FROM app.events ORDER BY created_at DESC LIMIT 1')).mappings().first()\n"
        "    eid=str(ev['id'])\n"
        "    existing=set(r[0] for r in s.execute(text(\"SELECT tablename FROM pg_tables WHERE schemaname='app'\")).all())\n"
        "for t in TABLES:\n"
        "    if t not in existing: continue\n"
        "    try:\n"
        "        with app_session() as s: s.execute(text('DELETE FROM app.'+t)); s.commit()\n"
        "    except Exception as e: print('skip',t,str(e)[:60])\n"
        "with app_session() as s:\n"
        "    users=[r[0] for r in s.execute(text(\"SELECT tm.user_id FROM app.team_members tm JOIN app.teams t ON t.id=tm.team_id WHERE t.event_id=CAST(:e AS uuid)\"),{'e':eid}).all()]\n"
        "    for u in users: flow.init_participant_flow(s, eid, str(u))\n"
        "    s.commit()\n"
        "    print('flow reset for', len(users), 'participants')\n"
    )
    rc, out = compose_run_python(code)
    ok = rc == 0
    check("reset participant flow", ok, out[-400:])
    return ok


def seed_reset() -> bool:
    hr("seed reset (fresh 15-minute event base)")
    if not compose_ps():
        finding(
            "compose stack not detected; cannot seed via docker. Start scripts/run_dev.sh or docker compose up first."
        )
        return False
    code = "import seed; seed.main(reset=True); print('seed reset OK')"
    rc, out = compose_run_python(code)
    ok = rc == 0
    check("seed.py --reset", ok, out[-400:])
    return ok


def apply_short_event_profile(duration_minutes: int, l1_window_s: int) -> bool:
    """Configure a fresh 15-minute event on the (persistent) seeded event.

    seed.py --reset does NOT truncate app.stages, so a long-lived DB keeps the
    original stage configs (which may predate the repair-ticket freeze). This
    rebuilds the level-stage state: L1 active with a real deadline of now +
    l1_window_s, L2 armed, L3/L4 draft, repair_tickets frozen on L3/L4, all
    publication markers cleared, event back to configured.
    """
    hr(f"event profile: duration={duration_minutes}m, L1 real deadline=+{l1_window_s}s")
    code = f"""
import json
from datetime import UTC, datetime, timedelta
from app.db import app_session
from sqlalchemy import text
import seed
DUR={duration_minutes}; WIN={l1_window_s}
with app_session() as s:
    ev=s.execute(text("SELECT id FROM app.events ORDER BY created_at DESC LIMIT 1")).mappings().first()
    eid=str(ev['id'])
    s.execute(text("UPDATE app.events SET duration_minutes=CAST(:d AS int), status='live' WHERE id=CAST(:e AS uuid)"),{{'d':DUR,'e':eid}})
    now=s.execute(text("SELECT clock_timestamp()")).scalar_one()
    rt=seed._repair_ticket_points()
    for n in range(1,5):
        cfg=s.execute(text("SELECT config FROM app.stages WHERE event_id=CAST(:e AS uuid) AND kind='level' AND ordinal=:n"),{{'e':eid,'n':n}}).mappings().first()
        c=cfg['config'] if cfg and cfg['config'] else {{}}
        if n in (3,4): c['repair_tickets']=rt
        else: c.pop('repair_tickets',None)
        if n==1:
            s.execute(text("UPDATE app.stages SET status='active', starts_at=:st, started_at=:st, ends_at=:en, ended_at=NULL, results_published_at=NULL, config=CAST(:c AS jsonb) WHERE event_id=CAST(:e AS uuid) AND kind='level' AND ordinal=1"),{{'st':now-timedelta(seconds=30),'en':now+timedelta(seconds=WIN),'c':json.dumps(c),'e':eid}})
        elif n==2:
            s.execute(text("UPDATE app.stages SET status='armed', starts_at=:st, started_at=NULL, ends_at=:en, ended_at=NULL, results_published_at=NULL, config=CAST(:c AS jsonb) WHERE event_id=CAST(:e AS uuid) AND kind='level' AND ordinal=2"),{{'st':now+timedelta(seconds=60),'en':now+timedelta(seconds=120),'c':json.dumps(c),'e':eid}})
        else:
            s.execute(text("UPDATE app.stages SET status='draft', starts_at=NULL, started_at=NULL, ends_at=NULL, ended_at=NULL, results_published_at=NULL, config=CAST(:c AS jsonb) WHERE event_id=CAST(:e AS uuid) AND kind='level' AND ordinal=:n"),{{'c':json.dumps(c),'e':eid,'n':n}})
    s.commit()
    print('event',eid,'duration',DUR,'L1 ends_at',(now+timedelta(seconds=WIN)).isoformat(),'repair_tickets',len(rt))
"""
    rc, out = compose_run_python(code)
    ok = rc == 0
    check("apply 15-minute event profile", ok, out[-400:])
    return ok


# --------------------------------------------------------------------------- #
# Phase A: preflight / deployment topology
# --------------------------------------------------------------------------- #


def phase_preflight() -> str | None:
    hr("A. preflight + deployment topology")
    h = c.get(f"{BASE}/health").json()
    check("participant API :8100 healthy", h.get("status") == "ok" and h.get("database_app") == "up", str(h)[:160])
    hs = c.get(f"{STAFF}/health").json()
    check("staff API reachable via :5174 proxy", hs.get("status") == "ok", str(hs)[:160])
    check("participant UI :5173 serves", c.get(PARTICIPANT_UI).status_code == 200)
    check("staff UI :5174 serves", c.get(STAFF_UI).status_code == 200)
    # split contract: staff families 404 on the participant origin, 401 anon on staff
    p404 = c.get(f"{BASE}/v1/admin/events").status_code
    check("participant origin 404s staff family (split)", p404 == 404, str(p404))
    s401 = c.get(f"{STAFF}/v1/admin/events").status_code
    check("staff origin gates staff family (401 anon)", s401 == 401, str(s401))
    # resolve the event
    oc = staff_client("organizer@example.com")
    step_up(oc)
    # P0: audit-chain health is a pre-event gate, not a release-time surprise.
    av = oc.get(f"{STAFF}/v1/admin/audit/verify").json()
    check("audit hash chain intact (pre-event gate)", av.get("intact") is True, str(av)[:200])
    if not av.get("intact"):
        broken_at = av.get("broken_at")
        finding(
            f"audit hash chain is BROKEN; all result release is fail-closed until it is repaired "
            f"(re-provision the DB or restore the chain). broken_at={broken_at}"
        )
    # P2: surface dead-lettered jobs up front (they never complete and block release).
    sh = oc.get(f"{STAFF}/v1/admin/system/health").json()
    dead = int((sh.get("jobs") or {}).get("dead", 0))
    if dead > 0:
        finding(
            f"{dead} dead-lettered job(s) present pre-event; requeue or clear them before go-live "
            "(dead jobs fail-close release)."
        )
    evs = oc.get(f"{STAFF}/v1/admin/events").json()["events"]
    if not evs:
        check("an event exists", False, "no events")
        return None
    ev = evs[0]
    print(f"  event: {ev['name']} status={ev['status']} id={ev['id']}")
    return ev["id"]


# --------------------------------------------------------------------------- #
# Phase B: start the event from organizer/admin
# --------------------------------------------------------------------------- #


def start_event(oc: httpx.Client, event_id: str) -> None:
    hr("B. start event from admin account (configured -> ready -> live)")
    step_up(oc)
    status = oc.get(f"{STAFF}/v1/admin/events").json()["events"][0]["status"]
    if status == "live":
        check("event already live (idempotent start)", True)
    else:
        if status != "ready":
            req(
                oc,
                "POST",
                f"/v1/admin/events/{event_id}/status",
                body={"status": "ready", "reason": "rehearsal: to ready"},
                label="event -> ready",
            )
        rd = oc.get(f"{STAFF}/v1/admin/events/{event_id}/readiness").json()
        for item in rd.get("items", []):
            req(
                oc,
                "POST",
                f"/v1/admin/events/{event_id}/readiness/{item['key']}",
                body={"state": "checked", "reason": "rehearsal: checked"},
                label=f"readiness {item['key']}",
            )
        req(
            oc,
            "POST",
            f"/v1/admin/events/{event_id}/status",
            body={"status": "live", "reason": "rehearsal: go live"},
            label="event -> live",
        )


# --------------------------------------------------------------------------- #
# Phase C: admin capability sweep (every admin page -> endpoints)
# --------------------------------------------------------------------------- #


def admin_sweep(oc: httpx.Client, event_id: str) -> dict:
    hr("C. admin capability sweep (page by page)")
    step_up(oc)
    ctx = {"event_id": event_id}

    # Overview / live ops
    req(oc, "GET", f"/v1/admin/events/{event_id}/live", label="Overview: live ops")
    req(oc, "GET", f"/v1/admin/events/{event_id}/progress", label="Live Operations: progress matrix")
    req(oc, "GET", "/v1/admin/system/health", label="Infrastructure: system health")
    req(oc, "GET", f"/v1/admin/events/{event_id}/readiness", label="Setup: readiness items")

    # Participants page
    req(oc, "GET", f"/v1/admin/events/{event_id}/participants", label="Participants: list")
    req(oc, "GET", f"/v1/admin/events/{event_id}/teams", label="Participants: teams")
    # create a throwaway team + participant, then move + delete the participant
    ok, _, team = req(
        oc,
        "POST",
        f"/v1/admin/events/{event_id}/teams",
        body={"name": f"Rehearsal Team {uuid.uuid4().hex[:4]}"},
        expect=201,
        label="Participants: create team",
    )
    if not ok:
        team = {}
    ctx["team_id"] = team.get("id") if isinstance(team, dict) else None
    if ctx["team_id"]:
        ok, _, part = req(
            oc,
            "POST",
            f"/v1/admin/events/{event_id}/participants",
            body={
                "email": f"rehearsal.{uuid.uuid4().hex[:6]}@example.com",
                "name": "Rehearsal Participant",
                "team_id": ctx["team_id"],
            },
            expect=201,
            label="Participants: create participant",
        )
        ctx["user_id"] = part.get("user_id") or part.get("id") if isinstance(part, dict) else None
        if ctx["user_id"]:
            req(
                oc,
                "PATCH",
                f"/v1/admin/events/{event_id}/participants/{ctx['user_id']}/team",
                body={"team_id": ctx["team_id"]},
                label="Participants: move to team",
            )
            req(
                oc,
                "DELETE",
                f"/v1/admin/events/{event_id}/participants/{ctx['user_id']}",
                expect=200,
                label="Participants: remove participant",
            )

    # Challenges page
    req(oc, "GET", f"/v1/admin/events/{event_id}/challenges", label="Challenges: list")
    req(oc, "GET", f"/v1/admin/events/{event_id}/assignment", label="Challenges: assignment")
    chs = oc.get(f"{STAFF}/v1/admin/events/{event_id}/challenges").json()
    ch_list = chs.get("challenges") or []
    ctx["challenge_id"] = ch_list[0]["id"] if ch_list else None

    # Ground-truth tabs (bugs/flags) - read side
    if ctx["challenge_id"]:
        req(
            oc,
            "GET",
            f"/v1/admin/challenges/{ctx['challenge_id']}/ground-truth/flags",
            label="Challenge Tools: GT flags list",
        )

    # Announcements
    req(
        oc,
        "POST",
        f"/v1/admin/events/{event_id}/announcements",
        body={"severity": "info", "audience": "all", "body": "Rehearsal announcement body."},
        expect=201,
        label="NotificationCentre: create announcement",
    )

    # Scoreboard / ledger / adjustments
    req(oc, "GET", f"/v1/admin/events/{event_id}/ledger", label="Scoreboard: ledger")
    if ctx.get("team_id"):
        req(
            oc,
            "POST",
            "/v1/admin/adjustments",
            body={
                "stage_id": _level_stage_id(oc, event_id, 1),
                "team_id": ctx["team_id"],
                "points": 1.0,
                "reason": "rehearsal manual adjustment",
            },
            expect=200,
            label="Scoreboard: manual adjustment",
        )

    # Disputes
    req(oc, "GET", "/v1/admin/disputes", label="Malpractice/Disputes: list")

    # Malpractice incidents
    req(oc, "GET", "/v1/admin/malpractice/event-types", label="Malpractice: event types")
    req(oc, "GET", f"/v1/admin/events/{event_id}/incidents", label="Malpractice: incidents")

    # Ops flags (kill switches) - read via system health already; try a benign flip
    req(
        oc,
        "POST",
        "/v1/admin/ops/flags/flag_auto_submit_enabled",
        body={"enabled": True, "reason": "rehearsal: ensure auto-submit on"},
        label="Ops: set auto-submit flag on",
    )

    # Integrity scan
    req(oc, "POST", "/v1/admin/integrity/scan", body={}, label="Infrastructure: integrity scan")

    # Audit
    req(oc, "GET", "/v1/admin/audit/verify", label="Audit: verify chain")
    req(oc, "GET", "/v1/admin/audit", label="Audit: list")

    # Exports
    req(oc, "GET", f"/v1/admin/events/{event_id}/export/results", label="Export: results CSV")

    # Users / sessions
    req(oc, "GET", "/v1/admin/users", label="AdminAccounts: users list")

    # Sidequest authoring (read)
    req(oc, "GET", f"/v1/admin/events/{event_id}/sidequest/revisions", label="SidequestEditor: revisions list")

    # Level ops (bootstrap is correctly refused once the event is live)
    req(
        oc,
        "POST",
        f"/v1/admin/events/{event_id}/levels/bootstrap",
        body={},
        expect=422,
        label="Live Operations: bootstrap refused post-live (correct)",
    )
    req(oc, "POST", "/v1/admin/jobs/auto-submit", body={}, label="Live Operations: trigger auto-submit")

    # Execution admin surfaces
    req(oc, "GET", "/v1/admin/execution/health", label="Execution: health view")
    req(oc, "GET", "/v1/admin/execution/toolchains", label="Execution: toolchains")
    req(oc, "POST", "/v1/admin/execution/fallback/heartbeat", body={}, label="Execution: fallback heartbeat")

    return ctx


def _level_stage_id(oc: httpx.Client, event_id: str, n: int) -> str:
    lv = oc.get(f"{STAFF}/v1/admin/events/{event_id}/live").json()
    for st in lv.get("stages", []):
        if st.get("kind") == "level" and int(st.get("ordinal") or 0) == n:
            return st["id"]
    # fallback: participant catalog
    pc = participant("p1.team1@example.com")
    for e in pc.get(f"{BASE}/v1/levels").json().get("levels", []):
        if int(e.get("level_no") or 0) == n:
            return e["stage_id"]
    return ""


# --------------------------------------------------------------------------- #
# Phase D: participant four-level flow (victim left inside L1 for auto-submit)
# --------------------------------------------------------------------------- #

TEAM1 = ["p1.team1@example.com", "p2.team1@example.com", "p3.team1@example.com", "p4.team1@example.com"]
TEAM2 = [
    "p1.team2@example.com",
    "p2.team2@example.com",
    "p3.team2@example.com",
    "p4.team2@example.com",
    "p5.team2@example.com",
]
VICTIM = "p5.team2@example.com"  # stays inside L1, auto-submitted at the real deadline


def level_catalog(pc: httpx.Client) -> dict[int, dict]:
    data = pc.get(f"{BASE}/v1/levels").json()
    return {int(r["level_no"]): r for r in data.get("levels", [])}


def ensure_level_active(oc: httpx.Client, n: int) -> bool:
    lead = participant(TEAM1[0])
    for action, required in (("seal", "draft"), ("arm", "sealed"), ("start", "armed")):
        st = level_catalog(lead).get(n, {}).get("status")
        if st == "active":
            break
        if st != required:
            continue
        sid = level_catalog(lead)[n]["stage_id"]
        oc.post(f"{STAFF}/v1/admin/stages/{sid}/control", json={"action": action, "reason": "rehearsal level active"})
    return level_catalog(lead).get(n, {}).get("status") == "active"


def participant_flow(oc: httpx.Client, event_id: str) -> dict:
    hr("D. participant four-level flow (victim left inside L1)")
    ctx = {}
    lead = participant(TEAM1[0])
    # repo lock (both teams) - tolerate an already-locked choice on a dirty DB
    for email, idem in ((TEAM1[0], "reh-lock-t1"), (TEAM2[0], "reh-lock-t2")):
        pc = participant(email)
        r = pc.post(
            f"{BASE}/v1/team/repo-lock",
            json={"option": "A", "confirm": True},
            headers={"Idempotency-Key": f"{idem}-{RUN_ID}"},
        )
        ok = r.status_code == 200 or (r.status_code == 409 and "REPO_ALREADY_LOCKED" in r.text)
        check(f"repo lock ({email})", ok, f"[{r.status_code}] {r.text[:120]}")
    check("L1 gate open after lock", lead.get(f"{BASE}/v1/levels/1/gate").json().get("allowed") is True)

    # L1 real deadline already set; everyone submits L1 EXCEPT the victim
    ensure_level_active(oc, 1)
    for email in TEAM1 + [e for e in TEAM2 if e != VICTIM]:
        pc = participant(email)
        pc.get(f"{BASE}/v1/levels/1/workspace")
        r = pc.post(
            f"{BASE}/v1/levels/1/submit",
            json={"flags": [], "confirm_empty": True},
            headers={"Idempotency-Key": f"reh-l1-{email}-{RUN_ID}"},
        )
        ok = r.status_code == 202 or (r.status_code == 409 and "LEVEL_ALREADY_SUBMITTED" in r.text)
        check(f"L1 submit ({email})", ok, f"[{r.status_code}] {r.text[:120]}")
    # victim enters L1 and stays (no submit)
    vpc = participant(VICTIM)
    vpc.get(f"{BASE}/v1/levels/1/workspace")
    ctx["victim"] = VICTIM
    return ctx


# --------------------------------------------------------------------------- #
# Phase E: real wall-clock auto-submit at the L1 deadline
# --------------------------------------------------------------------------- #


def wait_for_auto_submit(oc: httpx.Client, event_id: str, window_s: int) -> None:
    hr(f"E. real wall-clock auto-submit (waiting up to {window_s}s for the L1 deadline)")
    deadline = time.monotonic() + window_s + 120
    verified = False
    last = ""
    while time.monotonic() < deadline:
        last = _victim_l1_status(oc, event_id)
        if last in ("auto_submitted", "submitted", "done"):
            check(f"auto-submit fired at real deadline (victim L1={last})", True)
            verified = True
            break
        time.sleep(5)
    if not verified:
        check("auto-submit fired at real deadline", False, f"victim L1 status still '{last}'")
        finding(
            "auto-submit did not fire within the window; check worker leader + flag_auto_submit_enabled + L1 ends_at"
        )


def _victim_id(oc: httpx.Client, event_id: str) -> str:
    parts = oc.get(f"{STAFF}/v1/admin/events/{event_id}/participants").json()
    for p in parts.get("participants", []):
        if p.get("email") == VICTIM:
            return p.get("user_id") or p.get("id") or ""
    return ""


def _victim_l1_status(oc: httpx.Client, event_id: str) -> str:
    """L1 status of the designated victim (the one team-2 member still inside L1).

    Everyone except the victim submits L1 manually, so the victim is the unique
    member parked on level 1 with a pending status. Falls back to the email
    lookup when the participants list exposes it.
    """
    vid = _victim_id(oc, event_id)
    prog = oc.get(f"{STAFF}/v1/admin/events/{event_id}/progress").json()
    for team in prog.get("teams", []):
        for m in team.get("members", []):
            if vid and m.get("user_id") == vid:
                return (m.get("levels") or {}).get("1", "")
    # fallback: the lone member still inside level 1
    for team in prog.get("teams", []):
        for m in team.get("members", []):
            ptr = m.get("pointer") or {}
            if int(ptr.get("level_no") or 0) == 1 and ptr.get("node") in ("explain", "exec"):
                return (m.get("levels") or {}).get("1", "")
    return ""


# --------------------------------------------------------------------------- #
# Phase F: finish L1 release + L2/L3/L4 + evaluation pipeline + publication
# --------------------------------------------------------------------------- #


def drain(oc: httpx.Client, event_id: str, label: str, timeout_s: float = 120.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        sh = oc.get(f"{STAFF}/v1/admin/system/health").json()
        jobs = sh.get("jobs") or {}
        if int(jobs.get("queued", 0)) == 0 and int(jobs.get("running", 0)) == 0:
            return
        time.sleep(2)
    finding(f"drain timeout: {label}")


def clear_reviews(oc: httpx.Client) -> None:
    rc = staff_client("reviewer1@example.com")
    for _ in range(12):
        items = rc.get(f"{STAFF}/v1/review/queue").json().get("items", [])
        if not items:
            return
        for it in items:
            iid = it.get("review_item_id") or it.get("id")
            if rc.post(f"{STAFF}/v1/review/items/{iid}/claim").status_code != 200:
                continue
            rc.post(
                f"{STAFF}/v1/review/items/{iid}/decision",
                json={
                    "decision": "accept_full",
                    "rubric": {"functionality": 1, "root_cause": 1, "code_quality": 1, "testing": 1, "evidence": 1},
                },
            )
        drain(oc, "", "review clear")


def release_stage(oc: httpx.Client, event_id: str, sid: str, label: str) -> None:
    last = ""
    for attempt in range(1, 9):
        drain(oc, event_id, f"{label} pre {attempt}")
        clear_reviews(oc)
        step_up(oc)
        r = oc.post(f"{STAFF}/v1/admin/stages/{sid}/release", json={"action": "release", "reason": "rehearsal release"})
        if r.status_code == 200:
            check(f"{label} released", True)
            drain(oc, event_id, f"{label} publication")
            return
        last = f"[{r.status_code}] {r.text[:300]}"
        time.sleep(3)
    check(f"{label} released", False, f"release blocked after retries; last={last}")


RUN_ID = uuid.uuid4().hex[:8]


def _submit_level(pc: httpx.Client, n: int, body: dict, idem: str, label: str) -> None:
    pc.get(f"{BASE}/v1/levels/{n}/workspace")  # unlock (locked -> in_progress); tolerate barrier 409
    r = pc.post(f"{BASE}/v1/levels/{n}/submit", json=body, headers={"Idempotency-Key": f"{idem}-{RUN_ID}"})
    ok = r.status_code == 202 or (r.status_code == 409 and "LEVEL_ALREADY_SUBMITTED" in r.text)
    check(label, ok, f"[{r.status_code}] {r.text[:120]}")


def evaluation_pipeline(oc: httpx.Client, event_id: str) -> None:
    hr("F. finish levels + evaluation pipeline + publication")
    step_up(oc)
    # end + release L1 (victim now auto-submitted)
    l1 = _level_stage_id(oc, event_id, 1)
    oc.post(f"{STAFF}/v1/admin/stages/{l1}/control", json={"action": "end", "reason": "rehearsal end L1"})
    drain_auto(oc, event_id)
    release_stage(oc, event_id, l1, "L1")

    # L2, L3, L4 in order: each level is submitted, ended and released before the
    # next opens (the team gate needs the previous level closed).
    for n in (2, 3, 4):
        check(f"L{n} active", ensure_level_active(oc, n))
        for email in TEAM1:
            pc = participant(email)
            pc.get(f"{BASE}/v1/levels/{n}/workspace")  # unlock before upload
            if n <= 2:
                _submit_level(
                    pc, n, {"flags": [], "confirm_empty": True}, f"reh-l{n}-{email}", f"L{n} submit ({email})"
                )
            else:
                patch = b"--- a/app.js\n+++ b/app.js\n@@ -1 +1 @@\n-old\n+new\n"
                up = pc.post(f"{BASE}/v1/uploads", params={"level": n}, files={"file": (f"fix-{email}.patch", patch)})
                if up.status_code != 200:
                    check(f"L{n} artifact staged ({email})", False, up.text[:120])
                    continue
                aid = up.json().get("artifact_id")
                _submit_level(pc, n, {"artifact_id": aid, "flags": []}, f"reh-l{n}-{email}", f"L{n} submit ({email})")
        drain(oc, event_id, f"L{n} submits")
        sid = _level_stage_id(oc, event_id, n)
        oc.post(f"{STAFF}/v1/admin/stages/{sid}/control", json={"action": "end", "reason": f"rehearsal end L{n}"})
        drain_auto(oc, event_id)
        release_stage(oc, event_id, sid, f"L{n}")

    # results / leaderboard / team score
    lead = participant(TEAM1[0])
    for n in (1, 2, 3, 4):
        sid = _level_stage_id(oc, event_id, n)
        r = lead.get(f"{BASE}/v1/results/{sid}")
        check(
            f"L{n} results published",
            r.status_code == 200 and r.json().get("released") is True,
            f"[{r.status_code}] {r.text[:120]}",
        )
    score = lead.get(f"{BASE}/v1/team/score").json()
    check(
        "team score has released components",
        bool(score.get("levels") or score.get("released_total") is not None),
        str(score)[:160],
    )


def drain_auto(oc: httpx.Client, event_id: str) -> None:
    """Trigger the deadline scan and wait for the queue to settle."""
    for _ in range(6):
        oc.post(f"{STAFF}/v1/admin/jobs/auto-submit", json={})
        drain(oc, event_id, "auto-submit scan", timeout_s=60)
        prog = oc.get(f"{STAFF}/v1/admin/events/{event_id}/progress").json()
        pending = 0
        for team in prog.get("teams", []):
            for m in team.get("members", []):
                if (m.get("levels") or {}).get("1") in ("locked", "available", "in_progress"):
                    ptr = m.get("pointer") or {}
                    if int(ptr.get("level_no") or 0) == 1 and ptr.get("node") in ("explain", "exec"):
                        pending += 1
        if pending == 0:
            return
        time.sleep(3)


# --------------------------------------------------------------------------- #
# Phase G: isolated execution plane
# --------------------------------------------------------------------------- #


def execution_plane(oc: httpx.Client, event_id: str) -> None:
    hr("G. isolated execution plane (remote code capability)")
    # try to enable the runtime flag; the env ceiling (execution_enabled=False)
    # locks it -> 422 FEATURE_FLAG_INVALID is the correct fail-closed result.
    ok, _code, _body = req(
        oc,
        "POST",
        "/v1/admin/ops/flags/flag_execution_enabled",
        body={"enabled": True, "reason": "rehearsal: enable execution"},
        expect=422,
        label="Execution: flag_execution_enabled is locked (fail-closed)",
    )
    if ok:
        finding(
            "execution plane cannot be enabled at runtime: env ceiling execution_enabled=False "
            "locks the flag (422). 'Run code on remote server' is unavailable in this deployment."
        )
    # participant surface must report EXECUTION_DISABLED (503/403/409/422 all fail-closed)
    pc = participant(TEAM1[0])
    r = pc.post(f"{BASE}/v1/execution/sessions", json={"workspace_id": str(uuid.uuid4()), "level_no": 1})
    check(
        "participant execution surface is fail-closed (disabled)",
        r.status_code in (503, 403, 404, 409, 422),
        f"[{r.status_code}] {r.text[:120]}",
    )
    # organizer health view still reachable
    req(oc, "GET", "/v1/admin/execution/health", label="Execution: health view reachable")
    # dev-double note
    finding(
        "no isolated Podman runner is present in this environment; the only executor available "
        "is the dev subprocess double, itself gated by execution_enabled + allow_insecure_local_runner."
    )


# --------------------------------------------------------------------------- #
# Phase H: frontend <-> backend proxy contract
# --------------------------------------------------------------------------- #


def frontend_contract() -> None:
    hr("H. frontend <-> backend proxy contract")
    # participant origin: staff families 404, participant families OK
    for path in ("/v1/admin/events", "/v1/review/queue", "/v1/ops/flags", "/v1/testing/health"):
        check(f"participant UI 404s {path}", c.get(f"{PARTICIPANT_UI}{path}").status_code == 404)
    check("participant UI proxies /v1/me (401 anon)", c.get(f"{PARTICIPANT_UI}/v1/me").status_code == 401)
    # staff origin: staff families 401 anon (exist), participant family also reachable
    for path in ("/v1/admin/events", "/v1/review/queue", "/v1/ops/flags", "/v1/testing/health"):
        check(f"staff UI proxies {path} (401 anon)", c.get(f"{STAFF_UI}{path}").status_code == 401)
    check("staff UI proxies /v1/me (401 anon)", c.get(f"{STAFF_UI}/v1/me").status_code == 401)


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #


def main() -> int:
    global c
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--reset", action="store_true", help="seed.py --reset first (fresh DB; may fail on a long-lived DB)"
    )
    ap.add_argument("--seed", action="store_true", help="attempt seed.py --reset (non-idempotent on long-lived DB)")
    ap.add_argument(
        "--event-duration", type=int, default=8, help="event duration in minutes (default 8 = 4 rounds x 2 min)"
    )
    ap.add_argument(
        "--auto-submit-window",
        type=int,
        default=120,
        help="real seconds until the L1 deadline auto-submit fires (default 120 = 2 min/round; use 900 for a full 15-min event)",
    )
    ap.add_argument("--skip-execution", action="store_true")
    args = ap.parse_args()

    c = httpx.Client(timeout=20)
    print("== full deployed-event rehearsal ==")
    print(f"   participant {BASE} / staff {STAFF} / UI {PARTICIPANT_UI},{STAFF_UI}")
    print(f"   event {args.event_duration}m, real auto-submit window {args.auto_submit_window}s")

    if args.seed:
        seed_reset()
    if args.reset or args.seed:
        clear_queue()
        reset_flow()
    event_id = phase_preflight()
    if not event_id:
        return _finish()

    if not apply_short_event_profile(args.event_duration, args.auto_submit_window):
        finding("could not apply the 15-minute event profile; auto-submit timing may be wrong")

    oc = staff_client("admin@example.com")
    start_event(oc, event_id)
    admin_sweep(oc, event_id)
    participant_flow(oc, event_id)
    wait_for_auto_submit(oc, event_id, args.auto_submit_window)
    evaluation_pipeline(oc, event_id)
    if not args.skip_execution:
        execution_plane(oc, event_id)
    frontend_contract()

    return _finish()


def _finish() -> int:
    hr("summary")
    failed = [n for n, ok, _ in results if not ok]
    print(f"{len(results) - len(failed)}/{len(results)} checks passed")
    if failed:
        print("FAILED CHECKS:")
        for n in failed:
            print(f"  - {n}")
    if findings:
        print(f"\nWHAT IS OFF ({len(findings)} findings):")
        for f in findings:
            print(f"  - {f}")
    # machine-readable report
    report = {
        "generated_at": datetime.now(UTC).isoformat(),
        "checks_total": len(results),
        "checks_passed": len(results) - len(failed),
        "failed": failed,
        "findings": findings,
        "checks": [{"name": n, "ok": ok, "detail": d} for n, ok, d in results],
    }
    out = REPO_ROOT / "logs" / "rehearsal_report.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2))
    print(f"\nreport: {out}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
