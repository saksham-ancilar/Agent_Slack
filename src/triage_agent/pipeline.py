"""One Slack message in, one outcome out."""

import threading

from .actions import Actions, escape_slack
from .config import Config
from .llm import Claude
from .log import EventLog, Trace
from .rules import accept_duplicate, judge_triage
from .store import Store

_HUMAN_SUBTYPES = (None, "file_share", "thread_broadcast")


class Pipeline:
    def __init__(
        self,
        config: Config,
        store: Store,
        log: EventLog,
        claude: Claude,
        actions: Actions,
        channel: str,
        bot_user: str | None = None,
    ):
        self._config = config
        self._store = store
        self._log = log
        self._claude = claude
        self._actions = actions
        self._channel = channel
        self._bot_user = bot_user
        # shortcut: one message at a time, so two reports of one bug cannot both file it.
        # Lock per repo if the channel ever gets busy.
        self._lock = threading.Lock()

    def handle(self, event: dict) -> str:
        """Process a Slack message event and return the outcome. Never raises."""
        with self._lock:
            return self._handle(event)

    def _handle(self, event: dict) -> str:
        channel, ts = event.get("channel", ""), event.get("ts", "")
        trace = self._log.trace(channel, ts)

        dropped = self._drop_reason(event)
        if dropped:
            trace.decision("filter", "code", "skip", dropped)
            return "skip"
        if not self._store.claim(channel, ts):
            trace.decision("idempotency", "code", "skip", "already_processed")
            return "skip"

        try:
            outcome, url = self._triage(event, trace)
        except Exception as error:
            self._store.release(channel, ts)
            trace.decision("final", "code", "error", f"{type(error).__name__}: {error}")
            trace.summary("error")
            return "error"
        self._store.finish(channel, ts, outcome)
        trace.summary(outcome, url)
        return outcome

    def _drop_reason(self, event: dict) -> str | None:
        if event.get("channel") != self._channel:
            return "other_channel"
        if event.get("bot_id"):
            return "bot_message"
        if event.get("subtype") not in _HUMAN_SUBTYPES:
            return f"subtype_{event.get('subtype')}"
        if not (event.get("text") or "").strip():
            return "empty"
        thread_ts = event.get("thread_ts")
        if thread_ts and thread_ts != event.get("ts"):
            pending = self._store.pending(self._channel, thread_ts)
            if not pending or pending[0] != event.get("user"):
                return "unrelated_thread_reply"
        return None

    def _triage(self, event: dict, trace: Trace) -> tuple[str, str | None]:
        channel, ts = event["channel"], event["ts"]
        root = event.get("thread_ts") or ts
        text = event["text"]
        mention = f"<@{self._bot_user}>" if self._bot_user else None
        addressed = bool(mention and mention in text)
        if root != ts:
            text = self._actions.read_thread(trace, channel, root) or text
        if mention:
            text = text.replace(mention, "@triage-agent")

        decision = self._claude.triage(text, trace)
        trace.decision(
            "triage",
            "model",
            decision.category,
            decision.reasoning,
            decision.project_confidence,
        )
        verdict = judge_triage(decision, self._config)
        trace.decision(
            "rules",
            "code",
            verdict.action,
            verdict.reason,
            verdict.confidence,
            verdict.threshold,
        )

        if verdict.action == "help" or (verdict.action == "ignore" and addressed):
            # Someone talking to the agent always gets an answer, never silence.
            self._actions.reply(trace, channel, root, self._help_text())
            trace.decision("final", "code", "help", "addressed_to_agent")
            return "help", None
        if verdict.action == "ignore":
            return "ignore", None
        if verdict.action == "ask_split":
            self._actions.reply(
                trace,
                channel,
                root,
                "That looks like more than one issue. Please post each as its own message.",
            )
            self._store.resolve(channel, root)
            return "ask_split", None
        if verdict.action in ("ask_project", "ask_details"):
            return self._ask(event, root, verdict.action, decision.missing_details, trace), None
        return self._file(event, root, decision, trace)

    def _help_text(self) -> str:
        projects = ", ".join(self._config.projects)
        return (
            "Hi! I turn bug reports and feature requests in this channel into GitHub issues.\n"
            f"• Projects I know: {projects}\n"
            "• Clear report: I file it in the right repo, assign the developer "
            "and reply with the link\n"
            "• Already tracked: I link the existing issue instead\n"
            "• Unclear or vague: I ask in the thread\n"
            "Just post the problem, for example: "
            "_On the website the search box loses focus after every letter I type_"
        )

    def _ask(self, event: dict, root: str, action: str, missing: list, trace: Trace) -> str:
        channel = event["channel"]
        pending = self._store.pending(channel, root)
        if pending and pending[1] >= self._config.max_clarification_rounds:
            self._actions.reply(
                trace, channel, root, "I still can't file this. A teammate needs to take a look."
            )
            self._store.resolve(channel, root)
            trace.decision("final", "code", "escalate", "max_clarification_rounds")
            return "escalate"
        if action == "ask_project":
            names = ", ".join(self._config.projects)
            question = f"Which project is this about: {names}?"
        else:
            wanted = "; ".join(missing) or "what you did, what you expected and what happened"
            question = f"Could you add a bit more detail? I need: {escape_slack(wanted)}"
        self._actions.reply(trace, channel, root, question)
        self._store.ask(channel, root, event.get("user", ""))
        return action

    def _file(self, event: dict, root: str, decision, trace: Trace) -> tuple[str, str]:
        channel = event["channel"]
        project = self._config.projects[decision.project_key]
        marker = f"<!-- slack:{channel}/{root} -->"

        existing = self._actions.find_filed(trace, project.repo, marker)
        if existing:
            trace.decision("final", "code", "already_filed", "marker_found")
            return self._link(trace, channel, root, "Already filed", existing.url, "already_filed")

        candidates = self._actions.search_issues(trace, project.repo, decision.search_keywords)
        if candidates:
            judged = self._claude.judge_duplicate(
                f"{decision.title}\n{decision.body}", candidates, trace
            )
            number = accept_duplicate(judged, [c.number for c in candidates], self._config)
            trace.decision(
                "dup_judge",
                "model",
                "duplicate" if number else "no_duplicate",
                judged.reasoning,
                judged.confidence,
                self._config.thresholds.duplicate,
            )
            if number:
                url = next(c.url for c in candidates if c.number == number)
                return self._link(
                    trace, channel, root, "This is already tracked", url, "link_duplicate"
                )

        issue = self._actions.create_issue(
            trace, project.repo, decision.title, decision.body, project.assignee, marker
        )
        lead = f"Filed in {decision.project_key} and assigned to {project.assignee}"
        return self._link(trace, channel, root, lead, issue.url, "create")

    def _link(
        self, trace: Trace, channel: str, root: str, lead: str, url: str, outcome: str
    ) -> tuple[str, str]:
        self._actions.reply(trace, channel, root, f"{lead}: {url}")
        self._store.resolve(channel, root)
        return outcome, url
