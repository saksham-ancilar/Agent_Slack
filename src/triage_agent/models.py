"""Structured judgments Claude returns. Code in rules.py decides what to do with them."""

from typing import Literal

from pydantic import BaseModel


class TriageDecision(BaseModel):
    category: Literal["chat", "help", "bug", "feature"]
    actionable_confidence: float
    project_key: str | None
    project_confidence: float
    is_vague: bool
    has_multiple_issues: bool
    missing_details: list[str]
    title: str
    body: str
    search_keywords: list[str]
    reasoning: str


class DuplicateDecision(BaseModel):
    issue_number: int | None
    confidence: float
    reasoning: str
