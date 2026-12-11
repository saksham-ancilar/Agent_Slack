# Slack → GitHub triage agent

Reads one Slack test channel, decides whether each message is an actionable issue, files it in the right project's GitHub repo, assigns the developer and replies in the thread.

Claude decides; code enforces. See [`docs/WRITEUP.md`](docs/WRITEUP.md).

| Message | What the agent does |
|---|---|
| Casual chat | Nothing |
| Question to the agent, or a mention with no problem | Replies with what it can do |
| Clear bug or request | Files an issue, assigns it, replies with the link |
| Already tracked | Replies with the existing issue |
| Unclear project | Asks which project |
| Vague report | Asks for details; after 2 questions asks for a teammate |
| Two problems in one message | Asks for one message each |

## Setup

Needs [uv](https://docs.astral.sh/uv/).

```
uv sync
cp .env.example .env
```

### Slack

1. At api.slack.com/apps create an app **From a manifest** (YAML). For a public channel use `channels:history` and `message.channels` instead of the `groups` entries.

   ```yaml
   display_information:
     name: Triage Agent
   features:
     bot_user:
       display_name: triage-agent
   oauth_config:
     scopes:
       bot: [groups:history, chat:write]
   settings:
     event_subscriptions:
       bot_events: [message.groups]
     socket_mode_enabled: true
   ```

2. **Basic Information → App-Level Tokens**: generate one with `connections:write` → `SLACK_APP_TOKEN`.
3. **Install App** → copy the bot token → `SLACK_BOT_TOKEN`.
4. In the test channel: `/invite @triage-agent`. Put the channel ID in `ALLOWED_CHANNEL_ID`.

### GitHub

Create a fine-grained token limited to the test repos with **Issues: read and write** → `GITHUB_TOKEN`. Repos and assignees are set in `config/projects.yaml`; each assignee needs access to the repo.

### Claude

Free option: set `GROQ_API_KEY` from console.groq.com, and the judgments run on `openai/gpt-oss-120b`. Otherwise set `ANTHROPIC_API_KEY`. Without a key, the agent and evals call the logged-in `claude` CLI instead, which uses that account's plan.

## Run

```
uv run triage serve     # dry-run: reads and decides, writes nothing
```

Set `DRY_RUN=false` in `.env` to file issues and reply. The agent only sees messages sent while it is running.

## Logs and cost

Every decision, Claude call and Slack or GitHub call is a JSON line in `logs/agent.jsonl`, and is printed to the console.

```
uv run triage report [--since 2026-12-11] [--json]
```

To share with someone non-technical, write a web page they can open in any browser:

```
uv run triage report --html agent-log.html
open agent-log.html
```

It lists each message with its result, every decision and its reason, each Slack and GitHub call, tokens and estimated cost. Secrets are removed before anything is logged.

Costs are estimates from the prices in `config/projects.yaml`; the Anthropic console holds the billed figure.

## Tests and evals

```
uv run pytest                                        # fakes only, free
uv run python evals/run_eval.py --variant baseline   # calls Claude, costs money
uv run python evals/run_eval.py --variant improved
uv run python evals/run_eval.py --limit 5            # cheap smoke run
```

Results are written to `evals/results/`.
