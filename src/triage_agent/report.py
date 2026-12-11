"""Roll the event log up into per-message and total decisions, tool use, tokens and cost."""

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
            case "summary":
                row["outcome"] = event["final_outcome"]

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
