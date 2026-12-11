import json
from pathlib import Path

import pytest

from triage_agent.config import load_config
from triage_agent.log import EventLog
from triage_agent.models import DuplicateDecision, TriageDecision
from triage_agent.report import render, render_html, summarize
from triage_agent.rules import accept_duplicate, judge_triage
from triage_agent.store import Store

CONFIG = load_config(Path(__file__).parent.parent / "config/projects.yaml")


def triage(**changes) -> TriageDecision:
    fields = {
        "category": "bug",
        "actionable_confidence": 0.9,
        "project_key": "web",
        "project_confidence": 0.9,
        "is_vague": False,
        "has_multiple_issues": False,
        "missing_details": [],
        "title": "t",
        "body": "b",
        "search_keywords": [],
        "reasoning": "r",
    }
    return TriageDecision(**{**fields, **changes})


@pytest.mark.parametrize(
    ("changes", "action"),
    [
        ({}, "create"),
        ({"category": "chat"}, "ignore"),
        ({"category": "help"}, "help"),
        ({"actionable_confidence": 0.2}, "ignore"),
        ({"project_key": None}, "ask_project"),
        ({"project_key": "someone-elses-repo"}, "ask_project"),
        ({"project_confidence": 0.5}, "ask_project"),
        ({"project_confidence": float("nan")}, "ask_project"),
        ({"is_vague": True}, "ask_details"),
        ({"has_multiple_issues": True}, "ask_split"),
    ],
)
def test_judge_triage(changes, action):
    assert judge_triage(triage(**changes), CONFIG).action == action


@pytest.mark.parametrize(
    ("number", "confidence", "expected"),
    [(7, 0.9, 7), (7, 0.5, None), (99, 0.99, None), (None, 0.99, None)],
)
def test_accept_duplicate(number, confidence, expected):
    decision = DuplicateDecision(issue_number=number, confidence=confidence, reasoning="r")
    assert accept_duplicate(decision, [7, 8], CONFIG) == expected


def test_store_claims_once_and_counts_rounds(tmp_path):
    store = Store(tmp_path / "state.db")
    assert store.claim("C1", "1.0")
    assert not store.claim("C1", "1.0")
    store.release("C1", "1.0")
    assert store.claim("C1", "1.0")
    assert Store(tmp_path / "state.db").claim("C1", "1.0")  # unfinished claim, new process

    assert store.ask("C1", "1.0", "U1") == 1
    assert store.ask("C1", "1.0", "U1") == 2
    assert store.pending("C1", "1.0") == ("U1", 2)
    store.resolve("C1", "1.0")
    assert store.pending("C1", "1.0") is None


def test_log_records_cost_redacts_secrets_and_reports(tmp_path):
    path = tmp_path / "agent.jsonl"
    log = EventLog(path, CONFIG.pricing, dry_run=True, echo=lambda _: None)
    trace = log.trace("C1", "1.0")
    usage = {"input_tokens": 1000, "output_tokens": 100, "cache_read_input_tokens": None}
    trace.llm_call("triage", "claude-sonnet-5-5", usage, 10, "end_turn")
    trace.decision("rules", "code", "create", "clear_report", 0.9, 0.75)
    trace.tool_call(
        "github.create_issue",
        {"token": "abc", "body": "key sk-ant-xyz123"},
        "dry_run",
        0,
        "would create",
    )
    trace.summary("create")

    text = path.read_text()
    assert "abc" not in text and "sk-ant-xyz123" not in text
    events = [json.loads(line) for line in text.splitlines()]
    assert [e["type"] for e in events] == ["llm_call", "decision", "tool_call", "summary"]
    assert all(e["trace_id"] and e["run_id"] and e["dry_run"] for e in events)
    # 1000 * $2/M + 100 * $10/M
    assert events[-1]["total_cost_usd"] == pytest.approx(0.003)

    report = summarize(path)
    assert report["totals"]["cost_usd"] == pytest.approx(0.003)
    assert report["tools"] == {"github.create_issue dry_run": 1}
    assert report["outcomes"] == {"create": 1}
    assert "rules:code=create" in render(report)
    page = render_html(report)
    assert "New GitHub issue filed" in page and "clear_report" in page and "abc" not in page
