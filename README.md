# Chawkidaar 🛡️

A watchman for AI coding agents. You give it a task. It hands the task to an agent
such as Claude Code, runs your tests on the result, sends failures back to be fixed,
and then asks you. Nothing reaches your code until you say yes.

```mermaid
graph LR
    Task --> Agent[Agent works in a separate copy]
    Agent --> Checks[Your linter, types and tests]
    Checks -->|failed| Agent
    Checks -->|passed| You{You decide}
    You -->|approve| Branch[A commit on its own branch]
    You -->|reject| Gone[Copy deleted]
```

## Start

You need Python 3.10 or newer, git, and an agent such as
[Claude Code](https://claude.com/claude-code).

```bash
git clone https://github.com/Devansh5150/Chawkidaar.git
cd Chawkidaar
pip install -e .
```

Then, in the project you want help with (it needs at least one commit):

```bash
chawkidaar init                          # writes chawkidaar.yaml, look it over
chawkidaar run "Fix the failing date test"
```

When the checks pass, use `chawkidaar approve` or `chawkidaar reject` in another
window, or press a button in Telegram. Approved work is a commit on a branch named
`chawkidaar/<run>`. You merge it yourself.

## Commands

| Command | What it does |
|---|---|
| `chawkidaar init` | Writes `chawkidaar.yaml` with checks that suit the project |
| `chawkidaar run "task"` | Agent, checks, retries, then your decision |
| `chawkidaar approve` / `reject` | Decide |
| `chawkidaar resume` | Wait again after a restart |
| `chawkidaar status` | Show the last run |
| `chawkidaar start --every 300` | Keep watch: run the checks regularly, and say when they break or recover |
| `chawkidaar telegram-test` | Send yourself a test message |
| `chawkidaar doctor` | Check the installation |

All of them take `-C <folder>` to work on another project.

## Settings

`chawkidaar.yaml`, in the project:

```yaml
agent:
  agent_type: claude        # claude, antigravity, custom or mock
  model: sonnet
  timeout_seconds: 600
loop:
  max_retries: 3
verification:               # leave one empty to skip it
  lint_command: ruff check .
  type_check_command: ""
  test_command: python -m pytest -q
```

For any other agent, use `agent_type: custom` and set `command`. It gets the task on
standard input and should edit files in the folder that it runs in.

### Telegram

Make a bot with [@BotFather](https://t.me/BotFather), send it a message, and put these
in the project's `.env`, never in `chawkidaar.yaml`:

```bash
CHAWKIDAAR_TELEGRAM_ENABLED=true
CHAWKIDAAR_TELEGRAM_BOT_TOKEN=...
CHAWKIDAAR_TELEGRAM_CHAT_ID=...
```

Anyone in that chat can approve, so use a private one.

## What it protects, and what it doesn't

- The agent works in a separate git worktree on its own branch. Your folder and your
  uncommitted work stay as they are.
- What you approve is exactly what was checked. Files that the tests leave behind are
  dropped.
- Telegram presses count only from your chat, and only for the run that is waiting.
- The bot token is kept out of logs, out of errors, and away from the agent.
- An agent that hangs is stopped, along with everything that it started.
- It is **not a sandbox**. The agent and your tests are ordinary programs on your
  computer. Use an agent that you trust, and read the change before you merge it.
- In a new copy, folders that git ignores are missing, such as `node_modules`. If the
  checks need them, start the check with the install, for example `npm ci && npm test`.

## Development

```bash
pip install -e ".[dev]"
pytest
ruff check .
```

How it is built: [core loop engine](docs/core_loop_engine.md) and
[architecture notes](docs/architecture).

## License

[MIT](LICENSE)
