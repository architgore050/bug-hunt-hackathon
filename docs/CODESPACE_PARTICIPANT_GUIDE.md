# Participant Codespace and Gemini CLI guide (organizer view)

Status: implementation guide for organizers and reviewers. Describes the optional
participant coding-agent Codespace shipped in this branch. It does not change the
event AI policy (see the policy section).

## 1. What shipped

- `challenge-app/.devcontainer/` and `challenge-app-option-b/.devcontainer/`:
  a dev container definition for each Marina variant. The Codespace opens with
  Node.js 22 (Option A) or Python 3.12 plus Node 22 (Option B), the app
  dependencies installed, and the open-source Google Gemini CLI ready to run.
- `challenge-app/.gemini/settings.json` and
  `challenge-app-option-b/.gemini/settings.json`: project settings that disable
  Gemini CLI usage statistics and telemetry.
- `challenge-app/docs/CODESPACE.md` and
  `challenge-app-option-b/docs/CODESPACE.md`: the participant-facing guide,
  shipped inside the challenge tree.
- This document: the organizer view.

No secret is baked into either image. The Codespace sets only
`GEMINI_TELEMETRY_ENABLED=false`. The student authenticates the agent with their
own Google account at first run, and the credential is stored in the container
home directory, never in the repository.

## 2. How a participant uses it

1. The organizer publishes the challenge tree (the injected Option A or Option B
   build) as a Git repository the team can read.
2. The participant opens the repository, chooses "Code" then "Codespaces" then
   "Create codespace", and waits for the build.
3. The participant runs `gemini`, signs in with their own Google account, starts
   the app, and works ticket by ticket from the Level 3 brief.
4. The full participant steps are in the challenge tree's `docs/CODESPACE.md`.

The Codespace is a launch-and-attach workflow. The platform does not embed or
control the editor; the `assignments.codespace_url` field is the place to record
the deep link for a challenge version.

## 3. Publishing checklist

- Push the injected challenge tree to the participant repository for the option
  the team locked. The `.devcontainer` directory must sit at the repository root.
- Set `assignments.repo_url` and `assignments.codespace_url` for the challenge
  version. A Codespaces deep link has the shape
  `https://codespaces.new/<owner>/<repo>?devcontainer_path=.devcontainer/devcontainer.json`.
- Confirm the repository is readable by the participant account and that no
  organizer-only material is present. The build-time leakage lint in
  `scripts/build_marina_challenge.py` is the gate for that.
- Re-check the free-tier facts below on event day, since provider limits change.

## 4. Accounts, quotas and cost

- Gemini CLI, personal Google account: a daily request allowance, reported by
  Google as 1,000 model requests per user per day at the time of the tooling
  research (2026-11-22, `docs/AI_TOOLING_RESEARCH_AND_DECISION.md` section 2.2).
  Unverified for event day; re-check before the event.
- Gemini CLI, school or Workspace Google account: sign-in may require a Google
  Cloud project id. The participant guide tells the student to set
  `GOOGLE_CLOUD_PROJECT` in that case.
- GitHub Codespaces: free monthly core-hour allowance on personal accounts.
  Storage and idle-timeout rules also apply. The event does not buy Codespaces
  or inference.
- Organizer cost: zero. No organizer token, key, or paid plan is involved.

## 5. Privacy and data

- The agent runs under the participant's own Google account and terms. Prompts
  and code are processed by Google under those terms.
- The Codespace bakes in no event secret and no participant data.
- Usage statistics and telemetry are disabled by the project settings and the
  container environment variable.

## 6. Policy alignment (read before enabling)

The tooling research record (`docs/AI_TOOLING_RESEARCH_AND_DECISION.md`,
decision R2) keeps AI tools prohibited for the main scored task and requires an
explicit organizer decision, a rules version bump, and a config freeze before
participant AI use is allowed (R2.5). The challenge tree's Level 3 agent rules
(`agent/AGENT_RULES.md`) already permit a coding agent for repair work at Level 3
only, and the participant handbook still says "no AI tools for the main scored
task". Those two statements are in tension.

This Codespace is therefore shipped as an optional, organizer-gated capability.
Enabling it for participants on event day requires the R2.5 process. Until that
decision is recorded, the participant guide tells the student that the event
rules in force decide whether the agent may be used, and that the workspace works
as a plain editor if not. The handbook wording should be reconciled with the
Level 3 agent rules in the same decision.

## 7. Verification status

Verified locally in this branch:

- `devcontainer.json` files parse as JSON and reference published base images.
- The challenge trees still pass their own checks after the new files are added
  (the files do not touch application code).
- The participant file manifests are regenerated to include the new files.
- The leakage and flag-hygiene lints pass.

Not verified (needs a real Codespace and a Google account):

- The end-to-end Codespace build and the Gemini CLI sign-in flow.
- The exact free-tier quota on event day.
- Whether a school Workspace account can complete sign-in without a project id.

Treat those as unverified until someone opens a real Codespace.