# Optional coding-agent Codespace: organizer wiring

- Project: Bug Hunt CTF platform (Fall Back event, Software Development Club, VIT Bhopal University)
- Status: OPTIONAL and OFF by default for the lean Fall Back profile (the coding-agent IDE is not hosted in the default deployment; the per-student app containers still serve the Marina app). This path never blocks registration, coding, submission, evaluation, or results
- Audience: organizers and the build team

This document explains how to publish and hand out the optional coding-agent
GitHub Codespace. The participant-facing walkthrough is
[`codespace/PARTICIPANT_GUIDE.md`](../codespace/PARTICIPANT_GUIDE.md). The harness
packaging (devcontainer, Dockerfile, post-create, welcome, `.gitignore`)
lives under `codespace/`.

For the local deployment model (35 student containers on one organizer laptop,
with the RAM budget and shared-IP sign-in guidance), see
[`LOCAL_AGENT_HOSTING.md`](LOCAL_AGENT_HOSTING.md); the Codespace below remains
an alternative.

## What it is and what it is not

- It IS an optional Level 3 workspace: a ready-to-use browser VS Code Codespace
  with the Marina app, its dependencies, and TWO coding agents installed: the
  OpenAI Codex CLI (`codex`) and the open-source Gemini CLI (`gemini`, pinned).
  Aider is not included. The student signs in with their OWN ChatGPT or Google
  account.
- It is NOT a platform component. The Codespace is a separate GitHub repository
  a team opens; the platform never embeds, controls, or monitors it.
- It bakes in NO secret. The event never issues, stores, or sees any AI account,
  token, or key. The student's credentials are created at sign-in time under the
  Codespace's `$CODEX_HOME` (Codex) and `~/.gemini` (Gemini CLI) and are never
  part of the repository.

## Build the participant repository

The Codespace repository is assembled from one challenge option's participant
file set plus the harness. The builder reuses the challenge build's leakage lint,
so no organizer material can reach the Codespace.

```bash
# from the repo root, after the challenge build has produced the manifests
python3 scripts/build_codespace_repo.py --option a --out /tmp/marina-codespace-a
python3 scripts/build_codespace_repo.py --option b --out /tmp/marina-codespace-b
```

Each output directory is a normal repository root (challenge app + `.devcontainer/`
+ `CODESPACE.md` + `.gitignore`). The builder refuses to write inside the platform
repository and fails if the leakage lint finds any restricted token. The `agent/`
Level 3 brief directory is stripped; agent rules reach participants through the
platform Level 3 brief, and no credential path is created in the repository.

## Publish and hand out

1. Create one GitHub repository per option your event uses (A, B, or both). A
   single repository per option is enough for every team on that option; the
   challenge is identical across teams.
2. Give participants read access only. A Codespace clones the repository, and
   if a team could push to the shared template repository it could alter every
   other team's workspace. If teams need their own commits, have each team fork
   or create its own copy instead.
3. Push the assembled tree to that repository:

   ```bash
   cd /tmp/marina-codespace-a
   git init && git add -A && git commit -m "Marina coding-agent Codespace (Fall Back)"
   git remote add origin <your-new-repo-url>
   git push -u origin main
   ```

4. Share the Codespace launch with participants one of two ways:
   - the repository's Code > Codespaces menu (participants create their own), or
   - a deep link of the form `https://codespaces.new/<owner>/<repo>`.
5. Optionally set `codespace_url` on the team's assignment so the platform can
   surface the launch link. The assignment already carries `repo_url` and
   `codespace_url` fields (`app.assignments`); point `codespace_url` at the
   `https://codespaces.new/...` link. This is optional: the Codespace works
   without any platform change.

## Account and quota facts to communicate

- A free GitHub account is enough; Codespaces free core-hours are limited per
  month. Tell participants to stop the Codespace when idle.
- An account per agent is enough to sign in: a ChatGPT account for Codex, a
  Google account for Gemini CLI. Free-tier availability and limits vary by plan
  and vendor policy. A paid plan only raises limits; it is not required to sign
  in.
- Free-tier limits are set by OpenAI and Google and can change, and the Codex
  CLI version is whatever npm resolves (Gemini CLI is pinned). The Codespace is
  verified structurally; the exact limits on the day are whatever the
  participant's plan and the vendors' current policy allow.

## Fairness and rules posture

- The Codespace is a convenience, not a monitored exam terminal. The event's
  fairness controls (venue network isolation on the day, the honor clause, and
  human review of every submission) still apply.
- **Network conflict to resolve before handing this out.** The official preset
  is offline with an isolated venue network, and the Level 3 brief's agent
  rules say the agent gets no network access. A ChatGPT-backed agent needs
  network access to OpenAI, so this Codespace is unusable during an isolated
  round unless the organizers explicitly announce an agent-path amendment that
  permits it. Without that amendment, hand out only the local fallback, and
  tell participants to install its dependencies before the event.
- Agent use is a Level 3 path only. Levels 1 and 2 stay no-AI.
- Do not use the Codespace to reach outside the challenge app. The agent works
  only inside the repository, and the participant owns every change.

## What is verified and what is not

- Verified locally in this sandbox: both option repositories assemble; the
  devcontainer JSON is valid; the post-create script is valid bash; the leakage
  lint passes on the assembled trees (no organizer material, no `agent/`
  directory); the generated Option A tree passes `npm ci` + `npm test` (66/66)
  and `npm start` serves `/api/health` on 4173; the generated Option B tree
  passes `pip install -r requirements.txt` + `pytest` (66 passed) on a local
  Python 3.12 venv; the devcontainer image builds with `docker build`, the
  `postCreateCommand` runs `post-create.sh` inside the image, Option B runs on
  Python 3.12 (`python3.12`, via `uv`) with `npm`/`python3` also present,
  `codex --version` reports a working OpenAI Codex CLI install, and
  `gemini --version` reports the pinned Gemini CLI (0.72.0). No secret or
  credential appears in any layer; `$CODEX_HOME` and `~/.gemini` start with no
  credential (the Gemini settings file only disables telemetry).
- The harness supports "Sign in with ChatGPT" OAuth. Verified against the
  installed `codex` CLI that `codex login` is the ChatGPT OAuth flow and
  `codex login --device-auth` prints a device URL
  (`https://auth.openai.com/codex/device`) plus a one-time code; `codex login
  status` / `codex logout` manage the local credential; `codex` then runs the
  agent. No token, key, or account detail is read, stored, or shared by the
  event. Browser-redirect sign-in uses `localhost:1455`.
- Gemini CLI sign-in prints a Google OAuth URL and an authorization-code
  prompt inside the container, with no browser opened. Verified in a real
  container on the same image.
- Not verified here (needs a real GitHub Codespace and real accounts): the image
  build on GitHub's hosted builders, a complete OAuth round trip for either CLI
  against a live account, agent quality inside a real session, and current
  free-tier limits (they differ by vendor and can change). The Codex CLI
  version is whatever `@openai/codex` resolves to at image build time; Gemini
  CLI is pinned. Treat these as runtime-unverified until a participant
  completes one session end to end.
