import json
from types import SimpleNamespace

import pytest

from triage_agent.cli_backend import CliClient
from triage_agent.models import DuplicateDecision

GOOD = {"issue_number": 3, "confidence": 0.9, "reasoning": "r"}


@pytest.mark.parametrize(("output", "stop"), [(GOOD, "end_turn"), ({"nope": 1}, "success")])
def test_cli_runs_isolated_and_rejects_bad_output(output, stop):
    seen = {}

    def run(command, **kwargs):
        seen["command"] = command
        body = {"subtype": "success", "structured_output": output, "total_cost_usd": 0.01}
        return SimpleNamespace(stdout=json.dumps(body), stderr="")

    response = CliClient(run).beta.messages.parse(
        model="m",
        system="s",
        messages=[{"role": "user", "content": "x"}],
        output_format=DuplicateDecision,
        output_config={"effort": "low"},
    )
    command = seen["command"]
    assert command[command.index("--tools") + 1] == ""
    assert response.stop_reason == stop
    assert response.usage.model_dump()["cost_usd"] == 0.01
