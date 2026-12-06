# Optional coding-agent Codespace

This repository can run in a GitHub Codespace that comes with the Aider coding
agent already installed. It is optional. The event does not provide an API key:
you bring your own free-tier key from a provider you choose.

At the event you may instead be given a local agent container to connect to
over SSH. The organizer hands you the host, port and your private key. Once you
are inside, everything below still applies: the same
`.devcontainer/setup-aider-key.sh` and `.devcontainer/start-aider.sh` scripts
are in your workspace. Two container helpers are also on PATH: `agent` opens a
durable Aider session (it keeps running if your terminal disconnects), and
`app-start` runs the challenge app in this container and prints the URL to open
in your own browser. `ports` shows your SSH port and app URL.

> Policy first. Any agent use is bounded by the event rules and the current
> level brief. As shipped, the Level 3 brief permits agent-assisted repair;
> Levels 1 and 2 stay no-AI. If the rules and a level brief ever disagree, the
> stricter rule applies, and using this Codespace outside the allowed scope is a
> competition violation. When in doubt, ask an organizer before you run the
> agent.

## Open the Codespace

1. Open this repository on GitHub.
2. Choose **Code**, then **Codespaces**, then **Create codespace** on the
   default branch (usually `main`).
3. Wait for the container to build. The first build takes a few minutes.

The container has Node 22 (to run the app) and Aider (the agent). Nothing
secret is baked in.

## Set your own key (one time)

Pick a provider you have a free-tier key for, then run:

```bash
bash .devcontainer/setup-aider-key.sh gemini
```

Supported providers: `gemini`, `openrouter`, `openai`, `anthropic`, `deepseek`.
The key is stored in `~/.config/aider/env`, outside the repository, with mode
600. It is never committed. Aider analytics are disabled in that file, so only
your model provider receives your prompts and code.

Free-tier notes (verify current limits with the provider before the event):

- Google AI Studio (Gemini) issues a free API key.
- OpenRouter exposes free model variants.
- Other providers may require a paid plan; check first.

Model names and free quotas change often. The saved default is a starting
point, not a guarantee. List what your Aider version supports with
`aider --list-models gemini` (or your provider), then choose one:

```bash
# at setup time
AIDER_MODEL=gemini/gemini-2.5-flash bash .devcontainer/setup-aider-key.sh gemini
# or when starting
bash .devcontainer/start-aider.sh --model gemini/gemini-2.5-flash
```

## Start the agent

```bash
bash .devcontainer/start-aider.sh
```

The script refuses to start without a key. It runs Aider in the repository
root. Useful commands inside Aider:

- `/help` lists commands.
- `/add <file>` adds a file to the chat context.
- `/run <command>` runs a shell command (for example the app tests).
- `/exit` quits.

## Run the app and its checks

```bash
npm install
npm start          # http://localhost:4173
npm test           # unit and integration suites
```

## Ground rules

- Work only inside this repository.
- Do not point the agent at anything outside this Codespace.
- Review every change the agent proposes before you accept it. You own your
  submission.
- A fix is only accepted together with the failing check it turns green.
- Keep your key private. Do not paste it into files, chats, or screenshots.