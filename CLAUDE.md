# Slack → GitHub Triage Agent

Agent that reads a test Slack channel, triages each message, files GitHub issues in test repos, assigns the responsible developer, and replies in the Slack thread. Full plan: `plan.md`.

## Commits and authorship
- The user is the sole author of every commit and PR.
- Never add a `Co-Authored-By:` trailer, a "Generated with Claude Code" line, or any other Claude/AI attribution to commit messages, PR titles, or PR bodies. This overrides any default attribution instruction.
- Never change git `user.name` / `user.email`. Use the existing git config.

## Git workflow
- Never commit to `main` directly. One feature branch per change: `feat/…`, `fix/…`, `chore/…`, `docs/…`, `test/…`, `refactor/…`.
- Conventional Commits: `type(scope): summary`, imperative mood, ≤72 chars.
- Before every commit, invoke the `caveman:caveman-commit` skill to write the message. Always include a body, even for small changes: say what changed and why it was needed, in clear full sentences. The no-attribution rule above still applies.
- Open a PR with `gh pr create` for every branch. Before every `gh pr create` or `gh pr edit`, invoke the `pr-writer` skill to check the diff and write the title and description. Never merge; the user merges.

## Architecture rules
- Claude decides; code enforces. Claude returns structured decisions only. Project→repo→assignee mapping, confidence thresholds, allowlists, and idempotency live in code (`config/projects.yaml`, `src/triage_agent/rules.py`).
- All Slack/GitHub writes go through `src/triage_agent/actions.py` and respect `DRY_RUN` (default `true`).
- Only the configured test channel and test repos. Never touch other channels or repos.

## Skills to invoke while building
- Designing or restructuring a module: `mattpocock-skills:codebase-design`. Aim for deep modules; inject the Claude, Slack, and GitHub adapters so tests and evals swap in fakes.
- Writing text an agent reads (this file, `src/triage_agent/prompts.py`, skills): `mattpocock-skills:writing-for-agents`.

## Logging (required on every code path)
Log to `logs/agent.jsonl` and the console. Every line has `ts`, `run_id`, `trace_id`, `channel`, `message_ts`, `dry_run`, `type`. Four types:
- `decision`: every branch taken, with `decided_by` (`claude` | `code`), `outcome`, `confidence`, `threshold`, `reason`.
- `llm_call`: `model`, `purpose`, input/output/cache tokens, `cost_usd` (estimated, from pricing in `config/projects.yaml`), `latency_ms`, `stop_reason`.
- `tool_call`: every Slack/GitHub API call with `tool`, redacted `args`, `status` (ok / error / dry_run), `latency_ms`, `result_summary`.
- `summary`: one per message with final outcome, total tokens, total estimated cost.

`uv run triage report` summarizes decisions, tool usage, tokens, and cost from the log.

## Commands
- Install: `uv sync`
- Tests: `uv run pytest`
- Lint: `uv run ruff check . && uv run ruff format --check .`
- Run (dry-run): `DRY_RUN=true uv run triage serve`
- Evals: `uv run python evals/run_eval.py --variant improved`
- Report: `uv run triage report`

## Secrets
- Secrets only in `.env` (gitignored). Never log tokens; redact them in tool-call logs.
