"""Run the judgments on Groq's free tier instead of Claude.

Offers the one method llm.Claude needs, beta.messages.parse.
"""

import json
import time
import urllib.error
import urllib.request
from types import SimpleNamespace

from pydantic import ValidationError

URL = "https://api.groq.com/openai/v1/chat/completions"
MODEL = "openai/gpt-oss-120b"
ATTEMPTS = 5


class GroqClient:
    def __init__(self, api_key: str, open_url=urllib.request.urlopen, sleep=time.sleep):
        self._key = api_key
        self._open = open_url
        self._sleep = sleep
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self._parse))

    def _parse(self, *, system, messages, output_format, output_config, **_):
        schema = {**output_format.model_json_schema(), "additionalProperties": False}
        body = {
            "model": MODEL,
            "reasoning_effort": output_config["effort"],
            "messages": [{"role": "system", "content": system}, *messages],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": output_format.__name__, "strict": True, "schema": schema},
            },
        }
        data = self._post(body)
        choice = data["choices"][0]
        parsed = None
        if choice["finish_reason"] == "stop":
            try:
                parsed = output_format.model_validate_json(choice["message"]["content"])
            except ValidationError:
                pass
        usage = {
            "input_tokens": data["usage"]["prompt_tokens"],
            "output_tokens": data["usage"]["completion_tokens"],
            "cost_usd": 0.0,  # free tier
        }
        return SimpleNamespace(
            model=MODEL,
            usage=SimpleNamespace(model_dump=lambda: usage),
            stop_reason="end_turn" if parsed else choice["finish_reason"],
            parsed_output=parsed,
        )

    def _post(self, body: dict) -> dict:
        request = urllib.request.Request(
            URL,
            data=json.dumps(body).encode(),
            headers={
                "Authorization": f"Bearer {self._key}",
                "Content-Type": "application/json",
                "User-Agent": "triage-agent",
            },
        )
        for attempt in range(1, ATTEMPTS + 1):
            try:
                with self._open(request, timeout=60) as response:
                    return json.load(response)
            except urllib.error.HTTPError as error:
                # The free tier limits tokens per minute, so wait as told and try again.
                if error.code != 429 or attempt == ATTEMPTS:
                    detail = error.read().decode(errors="replace")[:300]
                    raise RuntimeError(f"Groq HTTP {error.code}: {detail}") from None
                wait = float(error.headers.get("retry-after") or 10 * attempt)
                if wait > 120:
                    raise RuntimeError(f"Groq daily limit reached; retry in {wait:.0f}s") from None
                self._sleep(wait)
