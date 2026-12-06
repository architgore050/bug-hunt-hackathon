# Optional participant coding-agent Codespace (Aider)

Status: describes the implementation as of 2026-12-06. English only; unverified
claims are marked "unverified". This feature is optional and is not wired into
the scored flow by default.

The deployment model for the event is now local per-student containers on the
organizer's laptop, not cloud Codespaces; see
`docs/LOCAL_AGENT_CONTAINERS.md`. The Codespace remains an optional practice
path for a student with their own GitHub account.

## What this is

An optional GitHub Codespace for the Marina challenge repository. It opens with
Node 22 (the application runtime) and the open-source Aider coding agent already
installed. The event provides no API key: each participant supplies their own
free-tier key from a provider they choose. No secret is baked into the image,
the repository, or the Codespace definition.

The participant-facing instructions live in `challenge-app/CODESPACE.md`, which
ships inside the challenge tree. This document is the organizer and maintainer
view.

## Where the files live

| Path | Role |
| --- | --- |
| `challenge-app/.devcontainer/devcontainer.json` | Codespace definition (build, ports, post-create hook) |
| `challenge-app/.devcontainer/Dockerfile` | Node 22 base plus Python and Aider via pipx |
| `challenge-app/.devcontainer/post-create.sh` | Installs Node dependencies and prints next steps |
| `challenge-app/.devcontainer/setup-aider-key.sh` | Stores the participant key in `~/.config/aider/env` (mode 600, outside the repo) |
| `challenge-app/.devcontainer/start-aider.sh` | Sources the saved key, refuses to run without one, launches Aider |
| `challenge-app/CODESPACE.md` | Participant quick start and ground rules |

The devcontainer lives in `challenge-app/` so it is copied into the generated
`challenge-app-injected/` tree by `scripts/build_marina_challenge.py`
(`copy_tree` ignores only `node_modules`, `data`, logs and caches). It therefore
ships to participants with the challenge repository and is listed in the
regenerated `PARTICIPANT_FILES.json`. The leakage lint scans the injected tree;
these files contain no restricted tokens.

## How a participant uses it

1. Open the challenge repository on GitHub, then Code, Codespaces, Create
   codespace on main.
2. Wait for the first build (a few minutes).
3. Run `bash .devcontainer/setup-aider-key.sh <provider>` and paste their own
   key. Supported providers: gemini, openrouter, openai, anthropic, deepseek.
   The model default can be overridden with `AIDER_MODEL=<name>` at setup time.
4. Run `bash .devcontainer/start-aider.sh` to start the agent in the repo root.
   Extra arguments go to Aider, for example `--model <name>`.

The scripts are deliberately small and readable. `start-aider.sh` sources the
saved key, checks that at least one known provider key is present, and exits
with instructions if none is found, so the agent is never started
unauthenticated.

## Publishing and the `codespace_url` field

The platform already models a per-assignment `codespace_url`
(`backend/migrations/0001_init.sql`, `backend/app/models_app.py`,
`GET /v1/assignments`). It is `null` today. To expose the Codespace from the
participant console, the organizer publishes the injected challenge tree as a
GitHub repository and sets that repository's Codespace URL on the assignment:

`https://codespaces.new/<owner>/<repo>?quickstart=1`

No backend change is required for the Codespace itself to work; the field is
the optional link from the platform to the published repository. Wiring the
field to a concrete URL is an organizer packaging step and is out of scope for
this change.

## Security and privacy posture

- No secret is committed. The key is written to `~/.config/aider/env`, outside
  the repository, mode 600, and is never read by the platform.
- The participant chooses the provider and therefore where prompts and code are
  sent. The provider's terms apply. This is the same data-safety caveat recorded
  in `docs/AI_TOOLING_RESEARCH_AND_DECISION.md` section 3: free tiers may use
  submitted content and may route it to human review. Aider analytics are
  disabled in the saved config (`AIDER_ANALYTICS=false`), so the only telemetry
  is what the model provider itself collects.
- The Codespace runs in GitHub's cloud, not on the venue LAN. It is not part of
  the offline competition network and must not be treated as an in-venue
  resource.
- The agent works only in the repository working tree. Participants are told to
  review every change before accepting it.

## Policy alignment (important)

`docs/AI_TOOLING_RESEARCH_AND_DECISION.md` decision R2 prohibits AI tools for
the main scored task, and `challenge-app/agent/AGENT_RULES.md` allows
agent-assisted repair in Level 3 only (Levels 1 and 2 stay no-AI). This
Codespace is therefore an optional, participant-supplied tool whose permitted
use is bounded by those rules and the current level brief. `CODESPACE.md` states
this at the top.

Open decision for the owner: whether the Codespace should be published for the
whole event or only for Level 3, and whether the `codespace_url` should be set
at all. Until that decision is recorded, the field stays `null` and the
Codespace is opt-in. See the risks section below.

## Verification performed

- `ruff` and Python import smoke checks: not applicable, no Python was added.
- Shell syntax: `bash -n` on every script in `.devcontainer/`.
- JSON validity: `devcontainer.json` parses as JSON (it is JSONC; comments are
  allowed by the devcontainer spec).
- Container image: built with Docker on 2026-12-06 from
  `challenge-app/.devcontainer/Dockerfile`. Inside the built image Node 22 and
  Aider 0.86.2 are on PATH; `start-aider.sh` refuses to start without a key,
  `setup-aider-key.sh` writes `~/.config/aider/env` with mode 600, and
  `start-aider.sh --version` launches Aider once a key is saved.
- `npm run build`: run to confirm the frontend build is unaffected (this change
  adds no frontend source).
- Leakage lint and manifest regeneration: `PARTICIPANT_FILES.json` regenerated
  for `challenge-app/` and checked to include the new files.

Not verified (no real Codespace was opened in this environment):

- The container image builds on GitHub's Codespaces build host (only a local
  Docker build was verified).
- The free-tier provider keys and model identifiers still resolve at event time.
  Model names and free quotas change frequently; verify before the event.
- The end-to-end participant journey inside a live Codespace.

## Risks and open questions

1. Policy conflict: R2 prohibits AI for the main scored task while this tool
   makes an agent available from Level 1. The level brief and honor clause are
   the only guard. The owner should decide whether to gate publication by level.
2. Offline event: the Codespace needs internet to reach the model provider, so
   it cannot be used from the isolated venue LAN. It is a bring-your-own
   preparation and practice aid, not an in-venue service. The Level 3 agent
   rules (`challenge-app/agent/AGENT_RULES.md` rule 1) also forbid network
   access and plugin installs for the agent, which conflicts with Aider
   reaching a provider. Those rules must be amended before the Codespace is
   used in a scored level; otherwise it is practice-only.
3. Provider drift: free-tier quotas and model names change. The defaults in
   `setup-aider-key.sh` are a starting point, not a guarantee.
4. Cost: a participant's own key can incur charges if they choose a paid model.
   The docs tell them to pick a free tier and to check first.
5. Maintenance: the devcontainer pins the Node 22 bookworm image tag. Revisit
   when Node 22 leaves maintenance or when the base image changes.