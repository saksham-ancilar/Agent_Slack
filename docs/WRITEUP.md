# Write-up

## Design

One Slack message runs through a fixed pipeline with at most two Claude calls. There is no open-ended agent loop: the steps are known in advance, so code orders them and Claude supplies judgment.

```
filter → claim → triage (Claude) → rules → marker check → search → duplicate judge (Claude) → act
```

## Who decides what

| Claude | Code |
|---|---|
| Chat, bug or feature | Whether confidence clears the threshold |
| Which project | Project → repo → assignee |
| Vague or several problems | What to ask, and when to stop asking |
| Which candidate is the same problem | The match must be a real candidate above threshold |

Claude has no tools and never chooses a repo, assignee or channel, so an injected instruction in a message cannot reach them.

## Guardrails

- Repo and channel allowlists, enforced in dry-run too.
- Dry-run unless `DRY_RUN=false`.
- One claim per message, plus a hidden marker in each issue.
- `@mentions` and HTML comments from Slack text are neutralized.
- A refusal or cut-off answer is never acted on.

## Evals

49 labeled messages with six seeded issues: chat, clear reports, unclear project, vague, duplicates, near-duplicates, follow-ups, escalation, split reports, prompt injection and Hinglish. Real Claude, fake Slack and GitHub.

`baseline` is a naive prompt; `improved` adds project descriptions and aliases and rules for each edge case. Both use the same code, thresholds and output schema.

| Metric | Baseline | Improved |
|---|---|---|
| Action accuracy | 83.7% | 98.0% |
| Project accuracy | 88.9% | 100% |
| Duplicate precision / recall | 100% / 100% | 100% / 100% |
| False creates | 0 | 0 |
| Errors | 0 | 0 |
| Input / output tokens | 113,124 / 32,999 | 151,421 / 25,047 |
| Estimated cost (49 cases) | $0.55 | $0.49 |
| Median latency per message | 6.0 s | 6.4 s |

One run per variant, `claude-sonnet-5-5` through the Claude Code CLI backend, 2026-12-11. Full results are in `evals/results/`. Latency includes CLI start-up and two runs sharing the machine; the CLI's token counts and cost can differ from direct API calls.

These numbers are for Claude. The free Groq backend (`openai/gpt-oss-120b`) was tested live in Slack, including a duplicate link, but has not been run through the evals.

**What changed the score.** Baseline ignored all four vague reports, so it never asked for details, and two follow-up cases failed with it. Project descriptions and an explicit definition of "vague" fixed that.

**Remaining miss.** `vague-04`, "app is broken again, please fix": the agent asked which project instead of asking for details. Both questions are reasonable, since "app" can mean the web app, so the prompt was not tuned to this case.

## Limits

- No backfill: messages sent while the agent is down are missed.
- Messages are handled one at a time.
- The marker check reads the 50 newest issues.
- If the SDK cannot parse an answer, that call's tokens are not logged.
- The eval set is small and written by the same author as the prompt, so scores are likely optimistic.
