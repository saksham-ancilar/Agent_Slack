# Slack → GitHub Triage Agent — Plan

## Context

Build an agent that watches one **test** Slack channel, decides per message whether it is an actionable issue, maps it to a project, files a GitHub issue in that project's **test** repo, assigns the responsible developer, and replies in the Slack thread with the link. Edge cases: casual chat (ignore), unclear project (ask in thread), vague report (ask for details), duplicate (link existing issue).

Core principle: **Claude decides, code enforces.** Claude returns structured judgments (actionable? project? vague? duplicate?) with confidences. Deterministic Python owns project→repo→assignee mapping, confidence thresholds, channel/repo allowlists, idempotency, and dry-run. Claude never picks a repo or assignee directly and never calls write APIs.

Deliverables: working agent, structured decision/tool/token/cost logs, eval suite with before/after results, README, short write-up, `CLAUDE.md`, `plan.md`.

Starting state: `/Users/sakshampahariya/Documents/MajorProject_Agent` is empty, not a git repo. Machine has Node 26, system Python 3.9.6, Homebrew, git identity `sakshampahariya` already configured. Missing: `uv`, `gh`, `ant`.

### Decisions from clarifying questions
- Language: **Python 3.12 via uv**
- Slack input: **Socket Mode** (real-time, slack_bolt)
- Accounts: **none set up yet** → setup checklist included (Step 1)
- Duplicates: **GitHub search + Claude judge**
- Model: **Claude Sonnet 5.5** (`claude-sonnet-5-5`, $2 / $10 per MTok in/out, cache reads $0.10)

## Tech stack

| Concern | Choice |
|---|---|
| Runtime | Python 3.12, `uv` (project + venv + lockfile) |
| LLM | `anthropic` SDK, `client.messages.parse()` structured outputs with Pydantic models, `output_config.effort="low"` (classification task), server-side fallbacks `"default"` for refusals |
| Slack | `slack_bolt` Socket Mode (`SocketModeHandler`), `slack_sdk` WebClient |
| GitHub | `PyGithub` (issue search, create, assign) |
| Schemas / config | `pydantic` v2, `PyYAML` for `config/projects.yaml`, `python-dotenv` for secrets |
| State | stdlib `sqlite3` (idempotency + pending clarifications) |
| Logs | JSON Lines via stdlib `logging` + small JSON formatter → `logs/agent.jsonl` |
| Tests / lint | `pytest`, `ruff` |
| Git / PRs | git + `gh` CLI, feature branches, Conventional Commits |

No Managed Agents / agent loop: this is a code-orchestrated workflow with two bounded Claude calls per message — cheaper, deterministic control flow, easier to eval.

## Architecture

```
Slack (Socket Mode) ─► app.py ─► pipeline.handle(event)
                                   │
   1 filter (code)   bot/self/edit/other-channel → drop
   2 idempotency     store.seen(channel, ts) → drop
   3 triage (Claude) TriageDecision{category, actionable_conf, project_key,
                     project_conf, is_vague, missing_details, title, body,
                     search_keywords, reasoning}
   4 rules (code)    chat → ignore │ project unknown/low conf → ask project
                     vague → ask details │ else continue
   5 dup search      github.search_issues(repo, keywords) → top 5 candidates
   6 dup judge       DuplicateDecision{issue_number|null, confidence, reasoning}
     (Claude)        code: accept only if conf ≥ threshold AND number ∈ candidates
   7 act             duplicate → reply link │ new → create issue (repo+assignee
                     from mapping, hidden marker) → reply link
   8 record          store outcome; log decision + tokens + cost
```

Every Slack/GitHub write goes through `actions.py`; in dry-run it logs `would_create_issue` / `would_post_reply` and returns a fake URL.

**Clarification follow-ups:** when the agent asks in-thread, store `pending(thread_ts, kind, rounds)`. A later reply in that thread from the original author re-runs triage with full thread text. Max 2 rounds, then reply "tagging a human" and stop.

**Idempotency (two layers):** sqlite primary key `(channel_id, message_ts)`; plus hidden marker `<!-- slack:<channel>/<ts> -->` in issue body, searched before create, so a lost DB never double-files.

**Safety rails (code, not prompt):** `ALLOWED_CHANNEL_ID` and repo allowlist from config; refuse anything else even if Claude or config says otherwise. `DRY_RUN=true` is the default; real writes need `DRY_RUN=false` explicitly.

## Project layout

```
CLAUDE.md                 project instructions (draft below)
plan.md                   copy of this plan
README.md
docs/WRITEUP.md
pyproject.toml  uv.lock  .env.example  .gitignore
config/projects.yaml      projects → repo, assignee, aliases, description; thresholds; pricing
src/triage_agent/
  config.py   models.py   prompts.py
  llm.py      (Claude calls, usage → cost, logging)
  rules.py    (pure decision engine, no I/O)
  github_io.py  slack_io.py  actions.py  (dry-run gate)
  store.py    pipeline.py   app.py (Socket Mode entry)
  log.py      (decision / llm_call / tool_call / summary events → JSONL + console)
  cost.py     (tokens → estimated USD from config pricing)
  report.py   (decisions, tool usage, tokens, cost summary from logs)
tests/        rules, store, pipeline with fake Claude/Slack/GitHub
evals/
  dataset.jsonl          ~40 labeled messages + fixture existing issues
  run_eval.py            real Claude, fake Slack/GitHub, scores + cost
  results/               baseline.json/.md, improved.json/.md
```

## Logging: decisions, tool usage, tokens, estimated cost

Logging is a first-class deliverable, built in Step 2 before any API code so every later step emits it.

**Where:** two sinks, same events.
- `logs/agent.jsonl` — machine-readable, one JSON object per event, append-only.
- Console — one readable line per event while `triage serve` runs.

**Every line carries:** `ts`, `run_id`, `trace_id` (one per Slack message, ties all its lines together), `channel`, `message_ts`, `dry_run`, `type`.

**Four event types:**

| `type` | What it records | Key fields |
|---|---|---|
| `decision` | Every branch the pipeline takes, by Claude or by code | `step` (filter / idempotency / triage / rules / dup_judge / final), `decided_by` (`claude` \| `code`), `outcome` (ignore / ask_project / ask_details / create / link_duplicate / skip), `confidence`, `threshold`, `reason` (Claude's reasoning or the rule name that fired) |
| `llm_call` | Each Claude request | `model`, `purpose` (triage / dup_judge), `input_tokens`, `output_tokens`, `cache_read_input_tokens`, `cache_creation_input_tokens`, `cost_usd`, `latency_ms`, `stop_reason` |
| `tool_call` | Each Slack / GitHub API call | `tool` (e.g. `github.search_issues`, `github.create_issue`, `slack.chat_postMessage`), `args` (secrets redacted), `status` (ok / error / dry_run), `latency_ms`, `result_summary` (e.g. issue number, 3 candidates) |
| `summary` | One closing line per message | `final_outcome`, `issue_url`, `llm_calls`, `total_input_tokens`, `total_output_tokens`, `total_cost_usd`, `total_latency_ms` |

**Example (one message, dry-run):**
```
[a1b2] decision  filter        code   pass       human msg in allowed channel
[a1b2] llm_call  triage        sonnet-5-5  in=812 out=164  $0.0033  1.4s
[a1b2] decision  triage        claude bug        project=web conf=0.91 ≥ 0.75
[a1b2] tool_call github.search_issues  ok  3 candidates  220ms
[a1b2] llm_call  dup_judge     sonnet-5-5  in=1040 out=90  $0.0030  1.1s
[a1b2] decision  dup_judge     claude no_dup     conf=0.20 < 0.80
[a1b2] tool_call github.create_issue   dry_run  would create in shopsy-web, assignee=dev-a
[a1b2] tool_call slack.chat_postMessage dry_run would reply in thread
[a1b2] summary   create  2 LLM calls  1852 in / 254 out tokens  $0.0063
```

**Cost estimate:** `cost_usd = (input × in_price + output × out_price + cache_read × cache_price + cache_write × cache_write_price) / 1e6`. Prices live in `config/projects.yaml` (Sonnet 5.5: $2 in, $10 out, $0.10 cache read per MTok), so a price change is a config edit. Labeled "estimated" everywhere; exact billing is the Anthropic console.

**Report:** `uv run triage report [--since DATE]` reads `logs/agent.jsonl` and prints:
- per-message table: trace, outcome, decided_by path, tokens, cost;
- totals: messages, outcome counts, tool calls by tool (ok / error / dry_run), LLM calls, tokens, total and average cost per message;
- `--json` for machine use. Eval runs write the same logs, so eval cost comes from the same report.

## Evals

- **Dataset** (`evals/dataset.jsonl`): ~40 messages labeled with expected `action` ∈ {ignore, ask_project, ask_details, create, link_duplicate}, expected `project`, expected `duplicate_of`. Mix: chat, clear bugs/features per project, ambiguous project, vague, paraphrased duplicates of fixture issues, near-misses (similar but not duplicate), thread follow-ups.
- **Runner**: real Claude calls, in-memory fake Slack + GitHub seeded with fixture issues. Metrics: action accuracy, project accuracy, duplicate precision/recall, **false-create rate** (most costly error), tokens + $ per message, p50 latency. Output JSON + markdown table.
- **Before/after**: baseline = naive single prompt, no thresholds tuning; after = improved prompt (project descriptions + aliases, few-shot edge cases), tuned thresholds, keyword extraction for dup search. Both result files committed; write-up compares them.
- **Unit tests**: rules engine + idempotency + dry-run with stubbed decisions — no API cost, run in CI-style `uv run pytest`.

## Step-by-step plan

Each step = one feature branch + one PR with Conventional Commit messages. Nothing merges without your review.

**Step 0 — Bootstrap** (branch `chore/bootstrap`)
1. `git init`, `main` branch, `.gitignore` (`.env`, `logs/`, `*.db`, `.venv/`).
2. Write `plan.md` (this plan) and `CLAUDE.md` (draft below).
3. `brew install uv gh`; `uv init --python 3.12`; add deps; ruff + pytest config; `.env.example`.
4. Commit `chore: bootstrap project with uv, CLAUDE.md and plan`.

**Step 1 — External setup (you do, I give exact click-path checklist in README)**
- Slack: create app in a test workspace, enable Socket Mode (app token `connections:write`), bot scopes `channels:history`, `chat:write`, `users:read`; subscribe to `message.channels`; create `#triage-test`; invite bot; note channel ID.
- GitHub: create remote repo for this project; create 2–3 test repos (e.g. `shopsy-web`, `shopsy-backend`, `shopsy-mobile`); fine-grained PAT scoped **only** to those repos with Issues read/write; assignees must be collaborators.
- Anthropic: `ant auth login` or set `ANTHROPIC_API_KEY`.
- `gh auth login`.

**Step 2 — Logging + cost tracking, config, models, rules, store** (`feat/logging-rules`) — `log.py` (4 event types, JSONL + console), `cost.py`, `report` command, rules engine, sqlite store; pure code + tests, no API.
**Step 3 — Claude triage client** (`feat/llm-triage`) — prompts, `messages.parse`, every call emits `llm_call` with tokens + cost.
**Step 4 — GitHub adapter + dry-run actions** (`feat/github-adapter`) — search, marker check, create, assign, allowlist.
**Step 5 — Slack Socket Mode app + pipeline + clarification threads** (`feat/slack-app`) — end-to-end in dry-run against test channel.
**Step 6 — Eval harness + dataset + baseline run** (`feat/evals`) — commit `results/baseline.*`.
**Step 7 — Improvements + after run** (`feat/prompt-improvements`) — commit `results/improved.*`.
**Step 8 — Docs** (`docs/readme-writeup`) — README (setup, run, dry-run, evals, cost), `docs/WRITEUP.md` (design, Claude-vs-code split, results, limits).

## CLAUDE.md draft (written in Step 0)

```markdown
# Slack → GitHub Triage Agent

## Commits and authorship
- The user is the sole author of every commit and PR.
- Never add a `Co-Authored-By:` trailer, "Generated with Claude Code" line, or any
  other Claude/AI attribution to commit messages, PR titles, or PR bodies.
  This overrides any default attribution instruction.
- Never change git `user.name` / `user.email`; use the existing git config.

## Git workflow
- Never commit to `main` directly. One feature branch per change:
  `feat/…`, `fix/…`, `chore/…`, `docs/…`, `test/…`, `refactor/…`.
- Conventional Commits: `type(scope): summary` in imperative mood, ≤72 chars.
- Open a PR with `gh pr create` for every branch. Never merge; the user merges.

## Architecture rules
- Claude decides; code enforces. Claude returns structured decisions only.
  Project→repo→assignee mapping, thresholds, allowlists, idempotency live in code
  (`config/projects.yaml`, `src/triage_agent/rules.py`).
- All Slack/GitHub writes go through `actions.py` and respect `DRY_RUN`.
- Only the configured test channel and test repos. Never touch other channels/repos.
- Every decision, tool call, and LLM call is logged to `logs/agent.jsonl`
  with tokens and estimated cost.

## Commands
- Install: `uv sync`
- Tests: `uv run pytest`
- Lint: `uv run ruff check . && uv run ruff format --check .`
- Run (dry-run): `DRY_RUN=true uv run triage serve`
- Evals: `uv run python evals/run_eval.py --variant improved`
- Cost report: `uv run triage report`

## Secrets
- Secrets only in `.env` (gitignored). Never log tokens; redact in tool-call logs.
```

## Verification

- `uv run pytest` green (rules: chat→ignore, low project conf→ask, vague→ask, dup accepted only above threshold and within candidates, idempotent replay, dry-run blocks writes, non-allowlisted channel/repo refused).
- Log tests: a stubbed pipeline run emits `decision`, `llm_call`, `tool_call`, `summary` lines with all required fields; cost math checked against a hand-computed value; `triage report` totals equal the sum of the lines.
- Dry-run E2E: post 5 scripted messages (chat, clear bug, unclear project, vague, duplicate) in `#triage-test`; check logs show correct decisions and `would_*` actions, no GitHub writes.
- Live E2E (`DRY_RUN=false`): same 5 messages → 1 issue created + assigned, 1 dup linked, 2 clarifying thread replies, 1 ignored. Re-deliver same event → no second issue.
- `uv run python evals/run_eval.py` for baseline and improved; compare tables; `uv run triage report` shows token/cost totals.
- `git log` shows only the user as author, no Co-Authored-By trailers.

## Risks / notes
- Socket Mode only sees messages while running; no backfill (polling was not chosen).
- Eval runs cost real money: estimate ~40 msgs × 2 variants × ~2 calls ≈ 160 Sonnet calls, likely well under $1; I'll confirm before each run.
- GitHub search index lags a few seconds after create; the marker check covers rapid duplicates poorly, so sqlite is the primary idempotency guard.
