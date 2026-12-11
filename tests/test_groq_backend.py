import io
import json
import urllib.error

from triage_agent.groq_backend import GroqClient
from triage_agent.models import DuplicateDecision


def test_waits_out_a_rate_limit_then_parses():
    answer = {"issue_number": None, "confidence": 0.1, "reasoning": "r"}
    reply = {
        "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(answer)}}],
        "usage": {"prompt_tokens": 900, "completion_tokens": 80},
    }
    calls, waits = [], []

    def open_url(request, timeout):
        calls.append(json.loads(request.data))
        if len(calls) == 1:
            raise urllib.error.HTTPError("u", 429, "slow", {"retry-after": "3"}, io.BytesIO(b""))
        return io.BytesIO(json.dumps(reply).encode())

    response = GroqClient("k", open_url, waits.append).beta.messages.parse(
        system="s",
        messages=[{"role": "user", "content": "x"}],
        output_format=DuplicateDecision,
        output_config={"effort": "low"},
    )
    assert waits == [3.0]
    assert response.parsed_output.issue_number is None
    assert response.usage.model_dump()["input_tokens"] == 900
    assert calls[0]["response_format"]["json_schema"]["strict"] is True
