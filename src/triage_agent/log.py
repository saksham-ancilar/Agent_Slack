"""Event log: one JSON line per decision, Claude call, tool call and message summary.

Callers open one Trace per Slack message and report what happened. Run ids, redaction,
cost estimates and per-message totals are handled here.
"""

import json
import re
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic

from .config import Price

_SECRET = re.compile(r"xox[a-z]-[\w-]+|xapp-[\w-]+|gh[pousr]_\w+|github_pat_\w+|sk-ant-[\w-]+")
_SECRET_KEY = re.compile(r"token|secret|password|authorization|api_key", re.IGNORECASE)
_TOKEN_FIELDS = (
    "input_tokens",
    "output_tokens",
    "cache_read_input_tokens",
    "cache_creation_input_tokens",
)


def redact(value):
    if isinstance(value, str):
        return _SECRET.sub("[redacted]", value)
    if isinstance(value, dict):
        return {
            k: "[redacted]" if _SECRET_KEY.fullmatch(str(k)) else redact(v)
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    return value


def estimate_cost(price: Price, usage: dict[str, int]) -> float:
    return (
        usage["input_tokens"] * price.input
        + usage["output_tokens"] * price.output
        + usage["cache_read_input_tokens"] * price.cache_read
        + usage["cache_creation_input_tokens"] * price.cache_write
    ) / 1_000_000


class EventLog:
    def __init__(
        self,
        path: Path,
        pricing: dict[str, Price],
        dry_run: bool,
        echo: Callable[[str], None] = print,
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.pricing = pricing
        self.dry_run = dry_run
        self._echo = echo
        self._run_id = uuid.uuid4().hex[:12]
        self._lock = threading.Lock()

    def trace(self, channel: str, message_ts: str) -> "Trace":
        return Trace(self, channel, message_ts)

    def _write(self, event: dict, text: str) -> None:
        line = {"ts": datetime.now(UTC).isoformat(), "run_id": self._run_id, **redact(event)}
        with self._lock:
            with self.path.open("a") as file:
                file.write(json.dumps(line, default=str) + "\n")
            self._echo(f"[{event['trace_id'][:4]}] {event['type']:<9} {redact(text)}")


class Trace:
    def __init__(self, log: EventLog, channel: str, message_ts: str):
        self._log = log
        self._base = {
            "trace_id": uuid.uuid4().hex[:12],
            "channel": channel,
            "message_ts": message_ts,
            "dry_run": log.dry_run,
        }
        self._started = monotonic()
        self._llm_calls: list[dict] = []

    def _emit(self, kind: str, text: str, **fields) -> None:
        self._log._write({**self._base, "type": kind, **fields}, text)

    def decision(
        self,
        step: str,
        decided_by: str,
        outcome: str,
        reason: str,
        confidence: float | None = None,
        threshold: float | None = None,
    ) -> None:
        text = f"{step:<12} {decided_by:<6} {outcome}"
        if confidence is not None:
            text += f" conf={confidence:.2f}"
        if threshold is not None:
            text += f" threshold={threshold:.2f}"
        self._emit(
            "decision",
            f"{text}  {reason}",
            step=step,
            decided_by=decided_by,
            outcome=outcome,
            reason=reason,
            confidence=confidence,
            threshold=threshold,
        )

    def llm_call(
        self,
        purpose: str,
        model: str,
        usage: dict[str, int | None],
        latency_ms: int,
        stop_reason: str | None,
    ) -> None:
        """usage holds the API's token counts. cost_usd is null for an unpriced model."""
        tokens = {name: usage.get(name) or 0 for name in _TOKEN_FIELDS}
        price = self._log.pricing.get(model)
        # The CLI backend reports its own list-price cost; the API does not.
        cost = usage.get("cost_usd")
        if cost is None and price:
            cost = estimate_cost(price, tokens)
        call = {**tokens, "cost_usd": cost}
        self._llm_calls.append(call)
        shown = "unknown" if cost is None else f"${cost:.4f}"
        self._emit(
            "llm_call",
            f"{purpose:<12} {model}  in={tokens['input_tokens']} "
            f"out={tokens['output_tokens']}  {shown}  {latency_ms}ms",
            purpose=purpose,
            model=model,
            latency_ms=latency_ms,
            stop_reason=stop_reason,
            **call,
        )

    def tool_call(
        self, tool: str, args: dict, status: str, latency_ms: int, result_summary: str
    ) -> None:
        """status is "ok", "error" or "dry_run"."""
        self._emit(
            "tool_call",
            f"{tool}  {status}  {result_summary}  {latency_ms}ms",
            tool=tool,
            args=args,
            status=status,
            latency_ms=latency_ms,
            result_summary=result_summary,
        )

    def summary(self, final_outcome: str, issue_url: str | None = None) -> None:
        calls = self._llm_calls
        input_tokens = sum(
            c["input_tokens"] + c["cache_read_input_tokens"] + c["cache_creation_input_tokens"]
            for c in calls
        )
        output_tokens = sum(c["output_tokens"] for c in calls)
        cost = sum(c["cost_usd"] or 0 for c in calls)
        self._emit(
            "summary",
            f"{final_outcome}  {len(calls)} LLM calls  "
            f"{input_tokens} in / {output_tokens} out tokens  ${cost:.4f}",
            final_outcome=final_outcome,
            issue_url=issue_url,
            llm_calls=len(calls),
            total_input_tokens=input_tokens,
            total_output_tokens=output_tokens,
            total_cost_usd=cost,
            cost_incomplete=any(c["cost_usd"] is None for c in calls),
            total_latency_ms=int((monotonic() - self._started) * 1000),
        )
