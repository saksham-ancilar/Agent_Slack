import json
import sys
from pathlib import Path

from triage_agent.config import load_config
from triage_agent.log import EventLog
from triage_agent.models import DuplicateDecision, TriageDecision

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "evals"))
from run_eval import run_case, score  # noqa: E402

CONFIG = load_config(ROOT / "config/projects.yaml")
DATA = json.loads((ROOT / "evals/dataset.json").read_text())


class Oracle:
    """Answers each case correctly, so a perfect score proves the harness can award one."""

    def __init__(self, case):
        self.case = case

    def triage(self, thread, trace):
        action = self.case["action"]
        first_turn = action == "create" and "follow_ups" in self.case and "agent:" not in thread
        project = self.case.get("project")
        return TriageDecision(
            category={"ignore": "chat", "help": "help"}.get(action, "bug"),
            actionable_confidence=0.9,
            project_key=None if action == "ask_project" or first_turn else project,
            project_confidence=0.9,
            is_vague=action in ("ask_details", "escalate"),
            has_multiple_issues=action == "ask_split",
            missing_details=[],
            title="t",
            body="b",
            search_keywords=[],
            reasoning="r",
        )

    def judge_duplicate(self, report, candidates, trace):
        return DuplicateDecision(
            issue_number=self.case.get("duplicate_of"), confidence=0.99, reasoning="r"
        )


def test_every_case_is_reachable_and_scores_perfectly(tmp_path):
    log = EventLog(tmp_path / "log.jsonl", CONFIG.pricing, False, echo=lambda _: None)
    cases = DATA["cases"]
    results = [run_case(c, DATA["issues"], CONFIG, Oracle(c), log) for c in cases]
    metrics = score(cases, results)
    assert metrics["action_accuracy"] == metrics["project_accuracy"] == 1
    assert metrics["duplicate_precision"] == metrics["duplicate_recall"] == 1
    assert metrics["false_creates"] == metrics["errors"] == 0
