"""The only path to Slack and GitHub: allowlists, dry-run and tool-call logging live here."""

import re
from collections.abc import Callable
from time import monotonic

from .github_io import Issue
from .log import Trace


class NotAllowed(RuntimeError):
    pass


def defang(text: str) -> str:
    """Stop Slack text from pinging GitHub users or forging our hidden marker."""
    return re.sub(r"@(?=\w)", "@​", text).replace("<!--", "<!​--")


def escape_slack(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class Actions:
    def __init__(self, github, slack, repos: set[str], channel: str, dry_run: bool):
        """github is a GitHubIssues, slack a SlackThreads, or fakes with the same methods."""
        self._github = github
        self._slack = slack
        self._repos = repos
        self._channel = channel
        self.dry_run = dry_run

    def find_filed(self, trace: Trace, repo: str, marker: str) -> Issue | None:
        self._check_repo(repo)
        issues = self._call(
            trace,
            "github.list_issues",
            {"repo": repo},
            lambda: self._github.recent(repo, "all"),
            lambda found: f"{len(found)} issues checked for marker",
        )
        return next((i for i in issues if marker in i.body), None)

    def search_issues(self, trace: Trace, repo: str, keywords: list[str]) -> list[Issue]:
        self._check_repo(repo)
        return self._call(
            trace,
            "github.search_issues",
            {"repo": repo, "keywords": keywords},
            lambda: self._github.search(repo, keywords),
            lambda found: f"{len(found)} candidates {[i.number for i in found]}",
        )

    def create_issue(
        self, trace: Trace, repo: str, title: str, body: str, assignee: str, marker: str
    ) -> Issue:
        self._check_repo(repo)
        title, body = defang(title)[:250], f"{defang(body)}\n\n{marker}"
        fake = Issue(0, title, body, f"dry-run://{repo}/issues/new")
        return self._call(
            trace,
            "github.create_issue",
            {"repo": repo, "title": title, "assignee": assignee},
            lambda: self._github.create(repo, title, body, assignee),
            lambda issue: f"{repo} {issue.url} assignee={assignee}",
            dry_result=fake,
        )

    def read_thread(self, trace: Trace, channel: str, thread_ts: str) -> str:
        self._check_channel(channel)
        return self._call(
            trace,
            "slack.conversations_replies",
            {"thread_ts": thread_ts},
            lambda: self._slack.thread_text(channel, thread_ts),
            lambda text: f"{len(text.splitlines())} lines",
        )

    def reply(self, trace: Trace, channel: str, thread_ts: str, text: str) -> None:
        self._check_channel(channel)
        self._call(
            trace,
            "slack.chat_postMessage",
            {"thread_ts": thread_ts, "text": text},
            lambda: self._slack.reply(channel, thread_ts, text),
            lambda _: "replied in thread",
            dry_result="",
        )

    def _check_repo(self, repo: str) -> None:
        if repo not in self._repos:
            raise NotAllowed(f"repo not in config: {repo}")

    def _check_channel(self, channel: str) -> None:
        if channel != self._channel:
            raise NotAllowed("channel is not the configured test channel")

    def _call(
        self,
        trace: Trace,
        tool: str,
        args: dict,
        run: Callable,
        describe: Callable,
        dry_result=None,
    ):
        """Writes pass dry_result; in dry-run they return it without calling out."""
        if self.dry_run and dry_result is not None:
            trace.tool_call(tool, args, "dry_run", 0, describe(dry_result))
            return dry_result
        started = monotonic()
        try:
            result = run()
        except Exception as error:
            elapsed = int((monotonic() - started) * 1000)
            trace.tool_call(tool, args, "error", elapsed, f"{type(error).__name__}: {error}")
            raise
        trace.tool_call(tool, args, "ok", int((monotonic() - started) * 1000), describe(result))
        return result
