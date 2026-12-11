"""Slack adapter. Dry-run, allowlist and logging are applied by actions.py, not here."""


class SlackThreads:
    def __init__(self, web):
        """web is a slack_sdk.WebClient."""
        self._web = web

    def thread_text(self, channel: str, thread_ts: str) -> str:
        messages = self._web.conversations_replies(channel=channel, ts=thread_ts, limit=50)
        lines = []
        for m in messages["messages"]:
            who = "agent" if m.get("bot_id") else f"reporter {m.get('user', '?')}"
            lines.append(f"{who}: {m.get('text', '')}")
        return "\n".join(lines)

    def reply(self, channel: str, thread_ts: str, text: str) -> None:
        self._web.chat_postMessage(
            channel=channel, thread_ts=thread_ts, text=text, unfurl_links=False
        )
