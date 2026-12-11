"""Run Claude through the Claude Code CLI when no API key is set.

Offers the one method llm.Claude needs, beta.messages.parse. The CLI runs with no tools,
settings, MCP servers or project files, so message text cannot make it act.
"""

import json
import os
import subprocess
import tempfile
from types import SimpleNamespace

from pydantic import ValidationError


class CliClient:
    def __init__(self, run=subprocess.run):
        self._run = run
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self._parse))

    def _parse(self, *, model, system, messages, output_format, output_config, **_):
        command = [
            "claude", "-p",
            "--model", model,
            "--effort", output_config["effort"],
            "--tools", "",
            "--setting-sources", "",
            "--strict-mcp-config",
            "--no-session-persistence",
            "--system-prompt", system,
            "--json-schema", json.dumps(output_format.model_json_schema()),
            "--output-format", "json",
        ]  # fmt: skip
        env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
        with tempfile.TemporaryDirectory() as empty:
            done = self._run(
                command,
                input=messages[0]["content"],
                capture_output=True,
                text=True,
                cwd=empty,
                env=env,
                timeout=120,
            )
        try:
            data = json.loads(done.stdout)
        except json.JSONDecodeError:
            raise RuntimeError(f"claude CLI failed: {done.stderr.strip()[:300]}") from None
        parsed = None
        if not data.get("is_error"):
            try:
                parsed = output_format.model_validate(data.get("structured_output"))
            except ValidationError:
                pass
        usage = {**data.get("usage", {}), "cost_usd": data.get("total_cost_usd")}
        return SimpleNamespace(
            model=model,
            usage=SimpleNamespace(model_dump=lambda: usage),
            stop_reason="end_turn" if parsed else data.get("subtype", "error"),
            parsed_output=parsed,
        )
