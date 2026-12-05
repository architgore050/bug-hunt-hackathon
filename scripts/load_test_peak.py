#!/usr/bin/env python3
"""Peak load test for 30-40 concurrent participants (dev/staging).

Simulates a read-heavy peak (dashboard/levels/content/submissions/score polling)
and an optional small submission burst. Designed for the 4-level event flow.

Usage:
  python scripts/load_test_peak.py --base http://127.0.0.1:8100 --users 40 --seconds 60
  python scripts/load_test_peak.py --base https://api.echoflow.in --users 40 --credentials-json /path/event_credentials_clean.json

Notes:
- Uses dev accounts only. Do not point at a real event you do not control.
- The script logs in as participants and exercises read endpoints; submission
  burst is off by default (enable with --with-submissions).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

DEFAULT_PARTICIPANTS = [
    ("falcon1@echoflow.in", "z#TGc0787FQa7^%0^p"),
    ("falcon2@echoflow.in", "u&X@%9q&UpOqN!y1Iv"),
    ("falcon3@echoflow.in", "uDPVlxYQjObZyvHfYl"),
    ("falcon4@echoflow.in", "%FIbF!9FduS3gIf1Ho"),
    ("lynx1@echoflow.in", "P!XYjimg*wmnw4YoRJ"),
    ("lynx2@echoflow.in", "n!M@XlFB6z1jVy14Uf"),
    ("lynx3@echoflow.in", "c9CdKd^rd%H8JEafRc"),
    ("lynx4@echoflow.in", "b!ka5Mox%iLpHCkn8z"),
    ("orion1@echoflow.in", "keph89SVeW1EjGHR*v"),
    ("orion2@echoflow.in", "m4E8IKxD%ph6UGemLW"),
    ("orion3@echoflow.in", "MID41t62e7Eve9msBb"),
    ("orion4@echoflow.in", "7m93s#5$dN!SwHGPNW"),
    ("viper1@echoflow.in", "%GeD@ldD!KOgyM0tbL"),
    ("viper2@echoflow.in", "F@yy8MdKSt0MJLHQHz"),
    ("viper3@echoflow.in", "P@YXSEKCahGB9ENDl*"),
    ("viper4@echoflow.in", "!Bc^zZBs8641aarueW"),
    ("zenith1@echoflow.in", "IGUu$kkCbkC9mSb%Oj"),
    ("zenith2@echoflow.in", "vleCsnHSiqfVM#rX8B"),
    ("zenith3@echoflow.in", "rSw@qVDnau0LR$8K6R"),
    ("zenith4@echoflow.in", "z&*iqp5hOX@W*H6Faa"),
]


@dataclass
class Sample:
    name: str
    ms: float
    status: int


def pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    xs = sorted(values)
    idx = min(len(xs) - 1, round((p / 100) * (len(xs) - 1)))
    return xs[idx]


def load_creds(path: str | None) -> list[tuple[str, str]]:
    if not path:
        return list(DEFAULT_PARTICIPANTS)
    data = json.loads(Path(path).read_text())
    return [(p["email"], p["password"]) for p in data.get("participants", [])]


async def timed_get(client: httpx.AsyncClient, name: str, url: str, samples: list[Sample]) -> httpx.Response:
    t0 = time.perf_counter()
    r = await client.get(url)
    samples.append(Sample(name, (time.perf_counter() - t0) * 1000, r.status_code))
    return r


async def login_one(base: str, email: str, password: str) -> str | None:
    async with httpx.AsyncClient(base_url=base, timeout=20) as c:
        r = await c.post(
            "/v1/auth/login",
            json={"email": email, "password": password},
            headers={"X-BHCTF-Client": "web"},
        )
        if r.status_code == 200:
            return r.json().get("access_token")
    return None


async def participant_loop(
    base: str,
    token: str,
    idx: int,
    deadline: float,
    samples: list[Sample],
    errors: list[str],
) -> None:
    headers = {"Authorization": f"Bearer {token}", "X-BHCTF-Client": "web"}
    async with httpx.AsyncClient(base_url=base, timeout=20, headers=headers) as c:
        while time.monotonic() < deadline:
            try:
                r = await timed_get(c, "me", "/v1/me", samples)
                if r.status_code != 200:
                    errors.append(f"me:{r.status_code}")

                await timed_get(c, "state", "/v1/state", samples)
                lr = await timed_get(c, "levels", "/v1/levels", samples)

                level_no = 1
                if lr.status_code == 200:
                    body = lr.json()
                    pointer = body.get("pointer") or {}
                    level_no = int(pointer.get("level_no") or 1)

                await timed_get(c, "content", f"/v1/levels/{level_no}/content", samples)
                await timed_get(c, "workspace", f"/v1/levels/{level_no}/workspace", samples)
                await timed_get(c, "submissions", "/v1/submissions", samples)
                await timed_get(c, "team_score", "/v1/team/score", samples)
            except Exception as e:  # noqa: BLE001
                errors.append(f"exc:{type(e).__name__}")
            # stagger polling to avoid synchronized bursts
            await asyncio.sleep(3 + (idx % 4))


async def submission_burst(base: str, tokens: list[str], samples: list[Sample], errors: list[str]) -> None:
    async with httpx.AsyncClient(base_url=base, timeout=20) as c:
        for i, token in enumerate(tokens[:10]):
            c.headers.update({"Authorization": f"Bearer {token}", "X-BHCTF-Client": "web"})
            payload = {
                "kind": "level_report",
                "level_no": 1,
                "title": f"Peak load report {i}",
                "file_path": "backend/app/routes/notes.py",
                "line_start": 10 + i,
                "line_end": 12 + i,
                "category": "input_validation",
                "description": "Peak load test report (dev only).",
            }
            t0 = time.perf_counter()
            try:
                r = await c.post(
                    "/v1/levels/1/flags",
                    json={"flags": [payload], "notes": "load test"},
                    headers={"Idempotency-Key": f"peak-load-{i}-{int(time.time())}"},
                )
                samples.append(Sample("submit", (time.perf_counter() - t0) * 1000, r.status_code))
                if r.status_code >= 500:
                    errors.append(f"submit:{r.status_code}")
            except Exception as e:  # noqa: BLE001
                errors.append(f"submit_exc:{type(e).__name__}")


def summarize(samples: list[Sample]) -> dict[str, dict[str, float | int]]:
    by_name: dict[str, list[Sample]] = {}
    for s in samples:
        by_name.setdefault(s.name, []).append(s)
    out: dict[str, dict[str, float | int]] = {}
    for name, items in sorted(by_name.items()):
        vals = [i.ms for i in items]
        errs = [i for i in items if i.status >= 400]
        out[name] = {
            "count": len(items),
            "errors": len(errs),
            "p50_ms": round(pct(vals, 50), 1),
            "p95_ms": round(pct(vals, 95), 1),
            "p99_ms": round(pct(vals, 99), 1),
            "max_ms": round(max(vals), 1) if vals else 0.0,
        }
    return out


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8100")
    ap.add_argument("--users", type=int, default=40, help="Concurrent participant sessions (30-40 recommended)")
    ap.add_argument("--seconds", type=int, default=60, help="Read phase duration")
    ap.add_argument("--credentials-json", help="Path to event_credentials_clean.json")
    ap.add_argument("--with-submissions", action="store_true", help="Run a small level-1 submit burst (dev only)")
    args = ap.parse_args()

    creds = load_creds(args.credentials_json)
    if not creds:
        raise SystemExit("no credentials found")

    # expand to requested user count by reusing accounts (simulates multiple sessions)
    selected: list[tuple[str, str]] = []
    while len(selected) < args.users:
        selected.extend(creds)
    selected = selected[: args.users]

    print(f"logging in {len(selected)} participant sessions against {args.base}")
    tokens: list[str] = []
    for email, pw in selected:
        tok = await login_one(args.base.rstrip("/"), email, pw)
        if tok:
            tokens.append(tok)
    print(f"logged in: {len(tokens)}/{len(selected)}")

    samples: list[Sample] = []
    errors: list[str] = []
    deadline = time.monotonic() + args.seconds

    tasks = [
        asyncio.create_task(participant_loop(args.base.rstrip("/"), tok, i, deadline, samples, errors))
        for i, tok in enumerate(tokens)
    ]
    await asyncio.gather(*tasks)
    # give a moment for tasks
    await asyncio.sleep(0)

    if args.with_submissions and tokens:
        await submission_burst(args.base.rstrip("/"), tokens, samples, errors)

    summary = summarize(samples)
    print(
        json.dumps(
            {
                "base": args.base,
                "users": len(tokens),
                "seconds": args.seconds,
                "summary": summary,
                "error_samples": errors[:20],
                "error_count": len(errors),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
