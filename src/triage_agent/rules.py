"""Pure enforcement of Claude's judgments. No I/O."""

from collections.abc import Collection
from dataclasses import dataclass
from typing import Literal

from .config import Config
from .models import DuplicateDecision, TriageDecision

Action = Literal["help", "ignore", "ask_split", "ask_project", "ask_details", "create"]


@dataclass(frozen=True)
class Verdict:
    action: Action
    reason: str
    confidence: float | None = None
    threshold: float | None = None


def judge_triage(decision: TriageDecision, config: Config) -> Verdict:
    """Return what to do with a message. "create" still needs the duplicate check."""
    limits = config.thresholds
    actionable = decision.actionable_confidence
    if decision.category == "help":
        return Verdict("help", "asked_about_agent")
    if decision.category == "chat":
        return Verdict("ignore", "chat")
    if not actionable >= limits.actionable:
        return Verdict("ignore", "low_actionable_confidence", actionable, limits.actionable)
    if decision.has_multiple_issues:
        return Verdict("ask_split", "multiple_issues")
    confidence = decision.project_confidence
    if decision.project_key not in config.projects:
        return Verdict("ask_project", "unknown_project", confidence, limits.project)
    if not confidence >= limits.project:
        return Verdict("ask_project", "low_project_confidence", confidence, limits.project)
    if decision.is_vague:
        return Verdict("ask_details", "vague_report")
    return Verdict("create", "clear_report", confidence, limits.project)


def accept_duplicate(
    decision: DuplicateDecision, candidates: Collection[int], config: Config
) -> int | None:
    """Return the duplicate's issue number only if it was a real candidate and confident enough."""
    if decision.issue_number not in candidates:
        return None
    if not decision.confidence >= config.thresholds.duplicate:
        return None
    return decision.issue_number
