"""GitHub adapter. Dry-run, allowlist and logging are applied by actions.py, not here."""

from collections import Counter
from dataclasses import dataclass
from itertools import islice

RECENT = 50


@dataclass(frozen=True)
class Issue:
    number: int
    title: str
    body: str
    url: str


def _issue(raw) -> Issue:
    return Issue(raw.number, raw.title, raw.body or "", raw.html_url)


class GitHubIssues:
    def __init__(self, github):
        """github is a github.Github."""
        self._github = github

    def recent(self, repo: str, state: str) -> list[Issue]:
        """Newest issues first. Unlike search, this has no indexing delay."""
        found = self._github.get_repo(repo).get_issues(state=state, sort="created")
        return [_issue(i) for i in islice(found, RECENT) if i.pull_request is None]

    def search(self, repo: str, keywords: list[str], limit: int = 5) -> list[Issue]:
        """Open issues matching the most keywords, topped up with the newest open ones."""
        hits: Counter = Counter()
        issues: dict[int, Issue] = {}
        for word in keywords[:4]:
            term = word.replace('"', "")
            query = f'repo:{repo} is:issue is:open "{term}"'
            for raw in islice(self._github.search_issues(query), limit):
                issues[raw.number] = _issue(raw)
                hits[raw.number] += 1
        ranked = [issues[number] for number, _ in hits.most_common(limit)]
        for issue in self.recent(repo, "open"):
            if len(ranked) >= limit:
                break
            if issue.number not in issues:
                ranked.append(issue)
        return ranked

    def create(self, repo: str, title: str, body: str, assignee: str) -> Issue:
        raw = self._github.get_repo(repo).create_issue(title=title, body=body, assignee=assignee)
        return _issue(raw)
