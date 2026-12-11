"""Roll the event log up into per-message and total decisions, tool use, tokens and cost."""

import html
import json
from collections import Counter
from pathlib import Path


def summarize(path: Path, since: str | None = None) -> dict:
    """since is an ISO date or datetime. Lines that are not valid JSON are counted, not fatal."""
    messages: dict[str, dict] = {}
    tools: Counter = Counter()
    bad_lines = 0
    lines = path.read_text().splitlines() if path.exists() else []
    for line in lines:
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            bad_lines += 1
            continue
        if since and event["ts"] < since:
            continue
        row = messages.setdefault(
            event["trace_id"],
            {
                "trace_id": event["trace_id"],
                "time": event["ts"][:19].replace("T", " "),
                "steps": [],
                "outcome": "unfinished",
                "path": [],
                "llm_calls": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_usd": 0.0,
            },
        )
        # Totals come from llm_call lines, so a message that crashed still counts its spend.
        match event["type"]:
            case "decision":
                row["path"].append(f"{event['step']}:{event['decided_by']}={event['outcome']}")
                row["steps"].append(
                    f"{event['decided_by']} decided {event['outcome']}: {event['reason']}"
                )
            case "llm_call":
                row["llm_calls"] += 1
                row["input_tokens"] += (
                    event["input_tokens"]
                    + event["cache_read_input_tokens"]
                    + event["cache_creation_input_tokens"]
                )
                row["output_tokens"] += event["output_tokens"]
                row["cost_usd"] += event["cost_usd"] or 0
            case "tool_call":
                tools[f"{event['tool']} {event['status']}"] += 1
                row["steps"].append(
                    f"{event['tool']} ({event['status']}): {event['result_summary']}"
                )
            case "summary":
                row["outcome"] = event["final_outcome"]
                row["issue_url"] = event.get("issue_url")

    rows = list(messages.values())
    totals = {
        key: sum(row[key] for row in rows)
        for key in ("llm_calls", "input_tokens", "output_tokens", "cost_usd")
    }
    totals["messages"] = len(rows)
    totals["average_cost_usd"] = totals["cost_usd"] / len(rows) if rows else 0.0
    return {
        "messages": rows,
        "outcomes": dict(Counter(row["outcome"] for row in rows)),
        "tools": dict(tools),
        "totals": totals,
        "bad_lines": bad_lines,
    }


def render(report: dict) -> str:
    out = ["MESSAGES (cost is estimated)"]
    for row in report["messages"]:
        out.append(
            f"  {row['trace_id']}  {row['outcome']:<14} in={row['input_tokens']:<6} "
            f"out={row['output_tokens']:<5} ${row['cost_usd']:.4f}  {' > '.join(row['path'])}"
        )
    out.append("OUTCOMES")
    out += [f"  {name}: {count}" for name, count in sorted(report["outcomes"].items())]
    out.append("TOOL CALLS")
    out += [f"  {name}: {count}" for name, count in sorted(report["tools"].items())]
    totals = report["totals"]
    out.append(
        f"TOTAL  {totals['messages']} messages, {totals['llm_calls']} LLM calls, "
        f"{totals['input_tokens']} in / {totals['output_tokens']} out tokens, "
        f"${totals['cost_usd']:.4f} (avg ${totals['average_cost_usd']:.4f} per message)"
    )
    if report["bad_lines"]:
        out.append(f"WARNING: skipped {report['bad_lines']} unreadable log lines")
    return "\n".join(out)


PLAIN = {
    "create": "New GitHub issue filed",
    "link_duplicate": "Linked to an existing issue",
    "already_filed": "Already filed earlier",
    "ignore": "Ignored (casual chat)",
    "help": "Explained what the agent does",
    "ask_project": "Asked which project",
    "ask_details": "Asked for more details",
    "ask_split": "Asked to split into separate messages",
    "escalate": "Handed to a teammate",
    "skip": "Skipped (not for the agent)",
    "error": "Failed, will retry",
    "unfinished": "Still running or interrupted",
}


def render_html(report: dict) -> str:
    """A self-contained page a non-technical reader can open in any browser."""
    e = html.escape
    totals = report["totals"]
    rows = []
    for row in report["messages"]:
        link = row.get("issue_url") or ""
        link = f'<a href="{e(link)}">{e(link)}</a>' if link.startswith("http") else e(link)
        steps = "".join(f"<li>{e(step)}</li>" for step in row["steps"])
        rows.append(
            f"<tr><td>{e(row['time'])}</td><td>{e(PLAIN.get(row['outcome'], row['outcome']))}"
            f"<br>{link}</td><td><ol>{steps}</ol></td>"
            f"<td>{row['input_tokens']:,} in<br>{row['output_tokens']:,} out</td>"
            f"<td>${row['cost_usd']:.4f}</td></tr>"
        )
    outcomes = "".join(
        f"<li>{e(PLAIN.get(name, name))}: {count}</li>"
        for name, count in sorted(report["outcomes"].items())
    )
    tools = "".join(
        f"<li>{e(name)}: {count}</li>" for name, count in sorted(report["tools"].items())
    )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Triage agent log</title>
<style>
body {{ font: 15px/1.5 system-ui, sans-serif; margin: 2rem; color: #222; }}
table {{ border-collapse: collapse; width: 100%; }}
th, td {{ border: 1px solid #ccc; padding: .5rem; text-align: left; vertical-align: top; }}
th {{ background: #f3f3f3; }}
ol {{ margin: 0; padding-left: 1.2rem; }}
</style></head><body>
<h1>Triage agent log</h1>
<p>{totals["messages"]} Slack messages handled, {totals["llm_calls"]} AI calls,
{totals["input_tokens"]:,} tokens in and {totals["output_tokens"]:,} out.
Estimated cost ${totals["cost_usd"]:.4f} (about ${totals["average_cost_usd"]:.4f} per message).</p>
<h2>What happened</h2><ul>{outcomes}</ul>
<h2>Calls to Slack and GitHub</h2><ul>{tools}</ul>
<h2>Each message</h2>
<table><tr><th>Time (UTC)</th><th>Result</th><th>Steps and reasons</th><th>Tokens</th>
<th>Est. cost</th></tr>{"".join(rows)}</table>
<p>"model" means the AI decided; "code" means a fixed rule decided.
Costs are estimates.</p>
</body></html>
"""
