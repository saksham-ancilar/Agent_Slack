"""Wire the real adapters and listen on Slack Socket Mode."""

import os
from pathlib import Path

from dotenv import load_dotenv
from github import Auth, Github
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from .actions import Actions
from .config import load_config
from .github_io import GitHubIssues
from .llm import Claude, make_client
from .log import EventLog
from .pipeline import Pipeline
from .slack_io import SlackThreads
from .store import Store

REQUIRED = ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN", "ALLOWED_CHANNEL_ID", "GITHUB_TOKEN")


def serve(log_path: Path) -> None:
    load_dotenv()
    missing = [name for name in REQUIRED if not os.environ.get(name)]
    if missing:
        raise SystemExit(f"Set these in .env first: {', '.join(missing)}")
    # Writes happen only when DRY_RUN is explicitly "false".
    dry_run = os.environ.get("DRY_RUN", "true").strip().lower() != "false"
    channel = os.environ["ALLOWED_CHANNEL_ID"]
    config = load_config()

    app = App(token=os.environ["SLACK_BOT_TOKEN"])
    actions = Actions(
        GitHubIssues(Github(auth=Auth.Token(os.environ["GITHUB_TOKEN"]))),
        SlackThreads(app.client),
        {p.repo for p in config.projects.values()},
        channel,
        dry_run,
    )
    pipeline = Pipeline(
        config,
        # Separate state per mode, so a dry run never hides a message from the live run.
        Store("state-dry.db" if dry_run else "state.db"),
        EventLog(log_path, config.pricing, dry_run),
        Claude(make_client(), config),
        actions,
        channel,
        app.client.auth_test()["user_id"],
    )

    @app.event("message")
    def on_message(event: dict) -> None:
        pipeline.handle(event)

    print(f"Listening on {channel} (dry_run={dry_run}). Ctrl-C to stop.")
    SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"]).start()
