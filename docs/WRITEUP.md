# Write-up (draft: eval results pending)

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
| Action accuracy | not run | not run |
| Project accuracy | not run | not run |
| Duplicate precision / recall | not run | not run |
| False creates | not run | not run |
| Estimated cost | not run | not run |

## Limits

- No backfill: messages sent while the agent is down are missed.
- Messages are handled one at a time.
- The marker check reads the 50 newest issues.
- If the SDK cannot parse an answer, that call's tokens are not logged.
- The eval set is small and written by the same author as the prompt, so scores are likely optimistic.
