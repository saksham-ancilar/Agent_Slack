import pytest

from triage_agent.actions import Actions, NotAllowed
from triage_agent.log import EventLog


class Explodes:
    def __getattr__(self, name):
        raise AssertionError(f"dry-run reached the network: {name}")


def make(tmp_path, github, dry_run):
    log = EventLog(tmp_path / "log.jsonl", {}, dry_run, echo=lambda _: None)
    return Actions(github, Explodes(), {"o/web"}, "C1", dry_run), log.trace("C1", "1")


def test_dry_run_writes_nothing_and_defangs(tmp_path):
    actions, trace = make(tmp_path, Explodes(), dry_run=True)
    issue = actions.create_issue(trace, "o/web", "t", "@boss <!-- x -->", "dev", "<!-- m -->")
    actions.reply(trace, "C1", "1", "hi")
    assert issue.url.startswith("dry-run://")
    assert "@boss" not in issue.body and issue.body.count("<!--") == 1


def test_refuses_other_repos_and_channels(tmp_path):
    actions, trace = make(tmp_path, Explodes(), dry_run=False)
    with pytest.raises(NotAllowed):
        actions.search_issues(trace, "o/production", ["x"])
    with pytest.raises(NotAllowed):
        actions.reply(trace, "C-general", "1", "hi")
    dry, trace = make(tmp_path, Explodes(), dry_run=True)
    with pytest.raises(NotAllowed):
        dry.create_issue(trace, "o/production", "t", "b", "dev", "m")
