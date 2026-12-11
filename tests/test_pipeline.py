from pathlib import Path

import pytest

from triage_agent.actions import Actions
from triage_agent.config import load_config
from triage_agent.github_io import Issue
from triage_agent.log import EventLog
from triage_agent.models import DuplicateDecision, TriageDecision
from triage_agent.pipeline import Pipeline
from triage_agent.store import Store

CONFIG = load_config(Path(__file__).parent.parent / "config/projects.yaml")


class FakeClaude:
    def __init__(self):
        self.triage_changes = {}
        self.duplicate_of = None

    def triage(self, thread, trace):
        fields = dict(
            category="bug",
            actionable_confidence=0.9,
            project_key="web",
            project_confidence=0.9,
            is_vague=False,
            has_multiple_issues=False,
            missing_details=[],
            title="Checkout broken",
            body="b",
            search_keywords=["checkout"],
            reasoning="r",
        )
        return TriageDecision(**{**fields, **self.triage_changes})

    def judge_duplicate(self, report, candidates, trace):
        return DuplicateDecision(issue_number=self.duplicate_of, confidence=0.95, reasoning="r")


class FakeGitHub:
    def __init__(self):
        self.issues = [Issue(7, "Old", "old", "url/7")]
        self.created = []

    def recent(self, repo, state):
        return self.issues + self.created

    def search(self, repo, keywords):
        return self.issues

    def create(self, repo, title, body, assignee):
        issue = Issue(8 + len(self.created), title, body, "url/new")
        self.created.append(issue)
        return issue


class FakeSlack:
    def __init__(self):
        self.replies = []

    def thread_text(self, channel, thread_ts):
        return "reporter U1: checkout broken\nagent: which project?\nreporter U1: web"

    def reply(self, channel, thread_ts, text):
        self.replies.append(text)


@pytest.fixture
def world(tmp_path):
    claude, github, slack = FakeClaude(), FakeGitHub(), FakeSlack()
    log = EventLog(tmp_path / "log.jsonl", CONFIG.pricing, False, echo=lambda _: None)
    repos = {p.repo for p in CONFIG.projects.values()}
    actions = Actions(github, slack, repos, "C1", dry_run=False)
    pipeline = Pipeline(CONFIG, Store(":memory:"), log, claude, actions, "C1", "UBOT")
    return pipeline, claude, github, slack


def message(ts="1", text="checkout broken", **extra):
    return {"channel": "C1", "ts": ts, "user": "U1", "text": text, **extra}


def test_creates_once_even_when_redelivered(world):
    pipeline, _, github, slack = world
    assert pipeline.handle(message()) == "create"
    assert pipeline.handle(message()) == "skip"
    assert len(github.created) == 1 and len(slack.replies) == 1


def test_duplicate_links_the_existing_issue(world):
    pipeline, claude, github, slack = world
    claude.duplicate_of = 7
    assert pipeline.handle(message()) == "link_duplicate"
    assert not github.created and "url/7" in slack.replies[0]


@pytest.mark.parametrize(
    "event",
    [
        message(channel="C2"),
        message(bot_id="B1"),
        message(subtype="message_changed"),
        message(ts="2", thread_ts="1"),
    ],
)
def test_filtered_events_never_reach_claude(world, event):
    pipeline, claude, _, slack = world
    claude.triage = None
    assert pipeline.handle(event) == "skip"
    assert not slack.replies


def test_follow_up_files_and_gives_up_after_two_questions(world):
    pipeline, claude, github, slack = world
    claude.triage_changes = {"project_key": None}
    assert pipeline.handle(message()) == "ask_project"
    assert pipeline.handle(message("2", "dunno", thread_ts="1")) == "ask_project"
    assert pipeline.handle(message("3", "dunno", thread_ts="1")) == "escalate"

    assert pipeline.handle(message("4", "it broke")) == "ask_project"
    claude.triage_changes = {}
    assert pipeline.handle(message("5", "web", thread_ts="4")) == "create"
    assert "slack:C1/4" in github.created[0].body


def test_two_issues_in_one_message_asks_to_split(world):
    pipeline, claude, github, slack = world
    claude.triage_changes = {"has_multiple_issues": True}
    assert pipeline.handle(message()) == "ask_split"
    assert not github.created and "own message" in slack.replies[0]


@pytest.mark.parametrize(
    ("category", "text", "outcome"),
    [
        ("help", "what can you do?", "help"),
        ("chat", "<@UBOT> hi", "help"),
        ("chat", "hi all", "ignore"),
    ],
)
def test_people_talking_to_the_agent_get_an_answer(world, category, text, outcome):
    pipeline, claude, _, slack = world
    claude.triage_changes = {"category": category}
    assert pipeline.handle(message(text=text)) == outcome
    assert bool(slack.replies) == (outcome == "help")


def test_failure_releases_the_message_for_retry(world):
    pipeline, claude, _, _ = world
    working = claude.triage
    claude.triage = lambda *_: 1 / 0
    assert pipeline.handle(message()) == "error"
    claude.triage = working
    assert pipeline.handle(message()) == "create"
