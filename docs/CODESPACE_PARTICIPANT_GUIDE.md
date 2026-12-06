# Participant Codespace and Gemini CLI guide (organizer view)

Status: implementation guide for organizers and reviewers. Describes the optional
participant coding-agent Codespace shipped in this branch. It does not change the
event AI policy (see the policy section).

Deployment model update (2026-12-06): the owner direction is that the agent
containers run locally on one organizer laptop for 35 students, not in cloud
Codespaces. That deployment is implemented and measured in
`docs/LOCAL_AGENT_POOL.md` (`scripts/agent_pool/`). This document remains the
optional Codespace alternative for teams that want a browser workspace.

## 1. What shipped

- `challenge-app/.devcontainer/` and `challenge-app-option-b/.devcontainer/`:
  a dev container definition for each Marina variant. The Codespace opens with
  Node.js 22 (Option A) or Python 3.12 plus Node 22 (Option B), the app
  dependencies installed, and the open-source Google Gemini CLI
  (`@google/gemini-cli`, command `gemini`) installed globally. Port forwarding
  is set for 4173 (Option A) / 8081 (Option B); Option A binds the app to
  `0.0.0.0` inside the container for forwarding. This is a real dev container,
  not a stub; it has not been opened in a live Codespace here (see verification).
- `challenge-app/.gemini/settings.json` and
  `challenge-app-option-b/.gemini/settings.json`: project settings that disable
  Gemini CLI usage statistics and telemetry.
- `challenge-app/docs/CODESPACE.md` and
  `challenge-app-option-b/docs/CODESPACE.md`: the participant-facing guide,
  shipped inside the challenge tree and included in `PARTICIPANT_FILES.json`.
- This document: the organizer view.

No secret is baked into either image. The Codespace sets only
`GEMINI_TELEMETRY_ENABLED=false` (and, for Option A, `MARINA_HOST=0.0.0.0`).
No `GEMINI_API_KEY`, no Google credential, no event flag, and no organizer
material is written into the container or the repository. The student
authenticates the agent with their own Google account at first run; the
credential is stored in the container home directory, never in the repository.
The event provides no token.

## 2. How a participant uses it

1. The organizer publishes the challenge tree (the injected Option A or Option B
   build) as a Git repository the team can read, with `.devcontainer/` at the
   repository root.
2. The participant opens the repository, chooses "Code" then "Codespaces" then
   "Create codespace", and waits for the build.
3. The participant runs `gemini`, signs in (with "Sign in with Google" if their
   account is offered it), starts the app, and works ticket by ticket from the
   Level 3 brief. Which sign-in options appear depends on Google's current rules
   for the account type.
4. The full participant steps are in the challenge tree's `docs/CODESPACE.md`.

The Codespace is a launch-and-attach workflow. The platform does not embed or
control the editor; the `assignments.codespace_url` field is the place to record
the deep link for a challenge version. Nothing the agent produces is submitted
automatically; only the participant's reports and, at Levels 3/4, fix artifact
reach the platform.

## 3. Publishing checklist

- Push the injected challenge tree to the participant repository for the option
  the team locked. The `.devcontainer` directory must sit at the repository root.
- Set `assignments.repo_url` and `assignments.codespace_url` for the challenge
  version. A Codespaces deep link has the shape
  `https://codespaces.new/<owner>/<repo>?devcontainer_path=.devcontainer/devcontainer.json`.
- Confirm the repository is readable by the participant account, that no
  organizer-only material is present, and that no secret is committed. The
  build-time leakage lint in `scripts/build_marina_challenge.py`, the
  side-quest leakage lint, `scripts/flag_hygiene_lint.py`, and
  `scripts/check_participant_bundle.sh` are the gates for that. The new
  `.devcontainer/`, `.gemini/`, and `docs/CODESPACE.md` files are participant
  content and pass those gates; `PARTICIPANT_FILES.json` is regenerated.
- Re-check the provider facts below on event day, since GitHub and Google
  provider terms change and several of Google's own pages disagree.
- Confirm the AI policy decision in section 5 is recorded before telling
  participants they may use the agent.

## 4. Accounts, quotas and cost

- **Gemini CLI personal free tier: conflicting provider statements; unverified.**
  The repository's tooling research (`docs/AI_TOOLING_RESEARCH_AND_DECISION.md`
  section 2.2, research date 2026-11-22) recorded, as verified then, that
  logging in with a personal Google account gives 1,000 model requests per user
  per day (and 60 per minute), and that an unpaid Gemini API key gives 250/day
  Flash-only. Independent checks on 2026-12-06 found Google's own sources
  disagreeing: the `google-gemini/gemini-cli` README states that free
  individual access and Google AI Pro/Ultra moved to Google's separate
  Antigravity CLI
  (`agy`) on 2026-06-18 and that Gemini CLI now targets Gemini Code Assist
  Standard/Enterprise or paid Gemini/Vertex keys, while `geminicli.com` quota
  pages still list a free Google-login allowance. The participant guide does
  not assert a guaranteed free individual tier; it tells students to check
  Google's live quota page and notes sign-in options depend on account type.
- **Do not rely on a stated number.** Exact size, reset cadence, model access,
  and which accounts qualify are set by Google and can change; re-verify on
  event day. No token, key, or organizer-funded credit is involved.
- **Fallback if personal free access is not offered:** Google's replacement
  Antigravity CLI (`agy`), an organizer-funded or student-provided Gemini API
  key, or Vertex AI (each with its own terms and limits); or simply not using
  the agent (it is optional; the workspace still works as a plain editor and
  the local checkout always works). Substituting a different tool is an
  organizer decision, not something this workspace does silently; this branch
  intentionally ships Gemini CLI as asked and surfaces the conflict rather than
  hiding it. A school or Workspace Google account may require
  `GOOGLE_CLOUD_PROJECT`.
- **School or Workspace accounts:** sign-in may require a Google Cloud project
  id. The participant guide tells students to set `GOOGLE_CLOUD_PROJECT`.
- **Network requirement:** the Codespace needs internet to build, to reach
  GitHub, and to reach Google's model service. The challenge app itself works
  offline once built. This matters for the event: the proposal lists the event
  as offline and the rules say AI services are unreachable during the round;
  this Codespace cannot change that and is itself an organizer decision.
- **GitHub Codespaces:** free monthly quota on personal accounts. As published
  by GitHub (re-verified 2026-12-06; provisional, check current docs and your
  own billing page), GitHub Free for personal accounts includes 120 core hours
  and 15 GB-month storage per month, usage stops when quota is spent unless a
  payment method is added, and organization-owned repositories are billed to
  the organization, not the student. Storage, idle-timeout (default 30 min),
  and prebuild rules also apply. The event does not buy Codespaces or inference
  and does not top up quota. A no-payment-method account is blocked once its
  free quota is used.
- **Organizer cost:** zero from this workspace. No organizer token, key, or paid
  plan is involved. Any cost would come from GitHub organization billing or a
  student/organizer choosing a paid provider tier, which this workspace does
  not enable.

## 5. Privacy and data

- The agent runs under the participant's own Google account and terms. Prompts
  and code are processed by Google under those terms, which differ by sign-in
  path. The repository's tooling research notes that on Google's unpaid API
  path content may be used to improve products and may be human-reviewed; that
  is Google's term, not this workspace's behavior. Organizers should not put
  event secrets, flags, or participant data in reach of the agent; participants
  are told not to paste secrets.
- The Codespace bakes in no event secret and no participant data.
- Usage statistics and telemetry are disabled by the project settings and the
  container environment variable. This stops the CLI reporting usage back; it
  does not stop Google processing prompts/code to answer them under account
  terms.

## 6. Policy alignment (read before enabling)

**Policy tension is surfaced, not resolved here.** The tooling research record
(`docs/AI_TOOLING_RESEARCH_AND_DECISION.md`, decision R2) keeps AI tools
prohibited for the main scored task and requires an explicit organizer decision,
a rules version bump, and a config freeze before participant AI use is allowed
(R2.5). The challenge tree's Level 3 agent rules
(`agent/AGENT_RULES.md`) already permit a coding agent for repair work at Level
3 only, on the condition that the organizer records the rules amendment, while
saying "Levels 1 and 2 stay no-AI". Those agent rules also say the agent has
**no network access, no plugin installs, no dependencies beyond
package.json/requirements.txt, and no access outside the workspace**, which a
Gemini CLI agent inherently cannot fully satisfy (it calls Google's model
service and needs network). The participant handbook says "No AI tools for the
main scored task" (and `docs/COMPETITION_RULES.md` says AI tools are prohibited
for the main scored task and AI services are unreachable during the round). The
event proposal lists the event as **offline**; this Codespace requires network.

These statements are in tension. This Codespace is therefore shipped as an
**optional, organizer-gated capability**. Enabling it for participants on event
day requires the R2.5 process (explicit recorded decision, rules version bump,
config freeze, reconciling the handbook, the Level 3 agent rules, the offline
and no-network wording, and the Gemini CLI free-tier conflict above). Until that
decision is recorded, the participant guide tells the student that the event
rules in force decide whether the agent may be used and that the workspace
works as a plain editor if not. This branch does not flip R2 or change any
event policy; it ships the mechanism and documents the tension for that
decision.

## 7. Verification status

Verified locally in this branch (run, not assumed):

- `devcontainer.json` files parse as JSON; fields use the documented dev
  container keys; referenced images are published (`mcr.microsoft.com/devcontainers/typescript-node:22-bookworm`,
  `mcr.microsoft.com/devcontainers/python:3.12`, feature `ghcr.io/devcontainers/features/node:1`;
  re-checked against provider registries 2026-12-06).
- The open-source Google Gemini CLI installs with `npm install -g @google/gemini-cli@0.72.0`
  (pinned; tested: Gemini CLI 0.72.0, `gemini --version`, `gemini --help`, Node 22) and
  reports missing auth without any token in a headless run; `.gemini/settings.json`
  keys match current provider docs (`telemetry.enabled`, `privacy.usageStatisticsEnabled`,
  and the `GEMINI_TELEMETRY_ENABLED` environment override).
- The challenge trees still pass their own checks after the new files are added
  (Option A clean 66/66 and injected 18/18; the injected tree carries the 12
  generated Level-1 checks and `npm run tc:l1` runs them, failing by design on the
  unfixed tree because each failure names a planted bug to report; Option B clean
  66/66 and injected 18/18; nothing touches application code).
- `PARTICIPANT_FILES.json` is regenerated to include the new files; the
  leakage lint, side-quest lint, flag-hygiene lint, docs-consistency lint, and
  `scripts/build_marina_challenge.py --skip-tests` plus `--option-b --skip-tests`
  complete. The default build's organizer hidden-test gate does not complete in
  this environment for a pre-existing reason unrelated to this branch: the
  repository root `package.json` declares `"type": "module"`, so Node treats the
  generated CommonJS hidden tests as ESM when they run from the repository root.
- No secret is present in any added file.
- With Docker, the published base images were opened and the postCreate steps
  were run: `@google/gemini-cli@0.72.0` installs globally as the configured
  remote user in the Node image (including the `sudo` fallback), the Option A app
  serves HTTP 200 on port 4173 with `MARINA_HOST=0.0.0.0`, and the Option B app
  serves HTTP 200 on port 8081 with `python -m uvicorn main:app` after
  `sudo python -m pip install -r requirements.txt`. The bare `uvicorn` console
  script is not usable in the Option B tree because the app's local `http`
  package shadows the standard library one unless the working directory is on
  `sys.path`; the Codespace guide therefore uses the module form. (The challenge
  tree's own README still documents the console form; that pre-existing content
  issue is out of scope here.)

Not verified (needs a real Codespace, a real Google account, and network):

- The end-to-end Codespace build on GitHub and the interactive Gemini CLI
  "Sign in with Google" flow; port forwarding on a live Codespace.
- **Whether a personal Google account can actually complete Gemini CLI sign-in
  and get a free model allowance on event day.** Google's own pages currently
  conflict (see section 4); this is the single biggest open risk and must be
  re-verified before enabling.
- The exact provider quota on event day, and GitHub Codespaces behavior for the
  specific repository owner/organizer setup.

Treat those as unverified until someone opens a real Codespace on event-day
network conditions.
