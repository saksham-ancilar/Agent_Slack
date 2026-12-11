"""Claude's two judgments. Each call is structured, logged with tokens and cost, and never acts."""

import os
from time import monotonic

import anthropic
from pydantic import BaseModel

from . import prompts
from .cli_backend import CliClient
from .config import Config
from .groq_backend import GroqClient
from .log import Trace
from .models import DuplicateDecision, TriageDecision


class NoDecision(RuntimeError):
    """Claude returned no usable structured answer (refusal or cut off)."""


def make_client():
    """Groq or Anthropic when its key is set, otherwise the local Claude Code login."""
    if os.environ.get("GROQ_API_KEY"):
        return GroqClient(os.environ["GROQ_API_KEY"])
    return anthropic.Anthropic() if os.environ.get("ANTHROPIC_API_KEY") else CliClient()


class Claude:
    def __init__(self, client, config: Config, variant: str = "improved"):
        """client is an anthropic.Anthropic (or a stand-in with beta.messages.parse)."""
        self._client = client
        self._config = config
        self._variant = variant

    def triage(self, thread: str, trace: Trace) -> TriageDecision:
        return self._ask(
            "triage",
            prompts.triage_system(self._config, self._variant),
            f"<slack_thread>\n{thread}\n</slack_thread>",
            TriageDecision,
            trace,
        )

    def judge_duplicate(self, report: str, candidates: list, trace: Trace) -> DuplicateDecision:
        existing = "\n".join(
            f'<issue number="{c.number}">\n{c.title}\n{c.body[:600]}\n</issue>' for c in candidates
        )
        return self._ask(
            "dup_judge",
            prompts.duplicate_system(self._variant),
            f"<new_report>\n{report}\n</new_report>\n{existing}",
            DuplicateDecision,
            trace,
        )

    def _ask[T: BaseModel](
        self, purpose: str, system: str, content: str, schema: type[T], trace: Trace
    ) -> T:
        started = monotonic()
        response = self._client.beta.messages.parse(
            model=self._config.model,
            max_tokens=4000,
            system=system,
            messages=[{"role": "user", "content": content}],
            output_format=schema,
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        trace.llm_call(
            purpose,
            response.model,
            response.usage.model_dump(),
            int((monotonic() - started) * 1000),
            response.stop_reason,
        )
        if response.stop_reason != "end_turn" or response.parsed_output is None:
            raise NoDecision(f"{purpose}: stop_reason={response.stop_reason}")
        return response.parsed_output
