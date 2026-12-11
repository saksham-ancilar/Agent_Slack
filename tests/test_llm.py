import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from triage_agent.config import load_config
from triage_agent.llm import Claude, NoDecision
from triage_agent.log import EventLog
from triage_agent.models import DuplicateDecision

CONFIG = load_config(Path(__file__).parent.parent / "config/projects.yaml")


def fake_client(stop_reason, parsed):
    usage = SimpleNamespace(model_dump=lambda: {"input_tokens": 500, "output_tokens": 50})
    response = SimpleNamespace(
        model=CONFIG.model, usage=usage, stop_reason=stop_reason, parsed_output=parsed
    )
    return SimpleNamespace(
        beta=SimpleNamespace(messages=SimpleNamespace(parse=lambda **_: response))
    )


@pytest.mark.parametrize("stop_reason", ["end_turn", "refusal"])
def test_every_call_is_logged_even_when_unusable(tmp_path, stop_reason):
    log = EventLog(tmp_path / "log.jsonl", CONFIG.pricing, True, echo=lambda _: None)
    decision = DuplicateDecision(issue_number=None, confidence=0.1, reasoning="r")
    claude = Claude(fake_client(stop_reason, decision), CONFIG)

    if stop_reason == "end_turn":
        assert claude.judge_duplicate("x", [], log.trace("C", "1")) == decision
    else:
        with pytest.raises(NoDecision):
            claude.judge_duplicate("x", [], log.trace("C", "1"))

    event = json.loads((tmp_path / "log.jsonl").read_text())
    assert (event["purpose"], event["input_tokens"]) == ("dup_judge", 500)
