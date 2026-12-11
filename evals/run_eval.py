"""Score the pipeline: real Claude, fake Slack and GitHub. Costs real money.

Usage: uv run python evals/run_eval.py --variant baseline|improved [--limit N]
"""

import argparse
import json
import statistics
from pathlib import Path

import anthropic
from dotenv import load_dotenv

from triage_agent import prompts, report
from triage_agent.actions import Actions
from triage_agent.config import Config, load_config
from triage_agent.github_io import Issue
from triage_agent.llm import Claude
from triage_agent.log import EventLog
from triage_agent.pipeline import Pipeline
from triage_agent.store import Store

HERE = Path(__file__).parent
CHANNEL = "EVAL"


class FakeGitHub:
    def __init__(self, issues: dict[str, list[Issue]]):
        self.issues = issues
        self.created: list[tuple[str, Issue]] = []

    def recent(self, repo, state):
        return self.issues.get(repo, [])

    def search(self, repo, keywords):
        words = [w.lower() for w in keywords]
        found = self.issues.get(repo, [])
        return sorted(found, key=lambda i: -sum(w in f"{i.title} {i.body}".lower() for w in words))[
            :5
        ]

    def create(self, repo, title, body, assignee):
        issue = Issue(100, title, body, f"eval://{repo}/100")
        self.created.append((repo, issue))
        return issue


class FakeSlack:
    def __init__(self):
        self.lines: list[str] = []

    def thread_text(self, channel, thread_ts):
        return "\n".join(self.lines)

    def reply(self, channel, thread_ts, text):
        self.lines.append(f"agent: {text}")


def run_case(case: dict, issues: list[dict], config: Config, claude, log: EventLog) -> dict:
    seeded: dict[str, list[Issue]] = {}
    for item in issues:
        repo = config.projects[item["repo"]].repo
        url = f"eval://{repo}/{item['number']}"
        seeded.setdefault(repo, []).append(Issue(item["number"], item["title"], item["body"], url))
    github, slack = FakeGitHub(seeded), FakeSlack()
    repos = {p.repo for p in config.projects.values()}
    actions = Actions(github, slack, repos, CHANNEL, dry_run=False)
    pipeline = Pipeline(config, Store(":memory:"), log, claude, actions, CHANNEL)

    outcome = None
    for ts, text in enumerate([case["text"], case.get("follow_up")], start=1):
        if text is None:
            break
        slack.lines.append(f"reporter U1: {text}")
        event = {"channel": CHANNEL, "ts": str(ts), "user": "U1", "text": text}
        if ts > 1:
            event["thread_ts"] = "1"
        outcome = pipeline.handle(event)

    project = duplicate = None
    if github.created:
        repo = github.created[0][0]
        project = next(k for k, p in config.projects.items() if p.repo == repo)
    elif outcome == "link_duplicate":
        url = slack.lines[-1].rsplit(" ", 1)[1]
        repo, number = url.removeprefix("eval://").rsplit("/", 1)
        project = next(k for k, p in config.projects.items() if p.repo == repo)
        duplicate = int(number)
    return {"id": case["id"], "got": outcome, "project": project, "duplicate_of": duplicate}


def score(cases: list[dict], results: list[dict]) -> dict:
    pairs = list(zip(cases, results, strict=True))
    routed = [(c, r) for c, r in pairs if c["action"] in ("create", "link_duplicate")]
    linked = [(c, r) for c, r in pairs if r["got"] == "link_duplicate"]
    duplicates = [(c, r) for c, r in pairs if c["action"] == "link_duplicate"]

    def right_link(c, r):
        return c.get("duplicate_of") == r["duplicate_of"]

    return {
        "cases": len(pairs),
        "action_accuracy": sum(c["action"] == r["got"] for c, r in pairs) / len(pairs),
        "project_accuracy": sum(c["project"] == r["project"] for c, r in routed)
        / max(len(routed), 1),
        "duplicate_precision": sum(right_link(c, r) for c, r in linked) / max(len(linked), 1),
        "duplicate_recall": sum(right_link(c, r) for c, r in duplicates) / max(len(duplicates), 1),
        "false_creates": sum(r["got"] == "create" and c["action"] != "create" for c, r in pairs),
        "errors": sum(r["got"] == "error" for _, r in pairs),
    }


def markdown(variant: str, metrics: dict, cases: list[dict], results: list[dict]) -> str:
    lines = [f"# Eval: {variant}", "", "| Metric | Value |", "|---|---|"]
    lines += [
        f"| {name} | {value:.4f} |" if isinstance(value, float) else f"| {name} | {value} |"
        for name, value in metrics.items()
    ]
    lines += ["", "## Misses", "", "| Case | Expected | Got |", "|---|---|---|"]
    lines += [
        f"| {c['id']} | {c['action']} | {r['got']} |"
        for c, r in zip(cases, results, strict=True)
        if c["action"] != r["got"]
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--variant", choices=prompts.VARIANTS, default="improved")
    parser.add_argument("--limit", type=int, help="first N cases only, for a cheap smoke run")
    args = parser.parse_args()
    load_dotenv()

    config = load_config()
    data = json.loads((HERE / "dataset.json").read_text())
    cases = data["cases"][: args.limit]
    log_path = Path(f"logs/eval-{args.variant}.jsonl")
    log_path.unlink(missing_ok=True)
    log = EventLog(log_path, config.pricing, dry_run=False)
    claude = Claude(anthropic.Anthropic(), config, args.variant)

    results = [run_case(case, data["issues"], config, claude, log) for case in cases]

    metrics = score(cases, results)
    totals = report.summarize(log_path)["totals"]
    events = [json.loads(line) for line in log_path.read_text().splitlines()]
    latencies = [e["total_latency_ms"] for e in events if e["type"] == "summary"]
    metrics |= {
        "input_tokens": totals["input_tokens"],
        "output_tokens": totals["output_tokens"],
        "estimated_cost_usd": totals["cost_usd"],
        "p50_latency_ms": statistics.median(latencies),
    }

    out = HERE / "results"
    out.mkdir(exist_ok=True)
    (out / f"{args.variant}.json").write_text(
        json.dumps({"metrics": metrics, "results": results}, indent=2) + "\n"
    )
    summary = markdown(args.variant, metrics, cases, results)
    (out / f"{args.variant}.md").write_text(summary)
    print(summary)


if __name__ == "__main__":
    main()
