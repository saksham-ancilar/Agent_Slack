"""`triage` command line."""

import argparse
import json
from pathlib import Path

from . import report

LOG_PATH = Path("logs/agent.jsonl")


def main() -> None:
    parser = argparse.ArgumentParser(prog="triage")
    commands = parser.add_subparsers(dest="command", required=True)
    show = commands.add_parser("report", help="decisions, tool use, tokens and estimated cost")
    show.add_argument("--since", help="ISO date or datetime, UTC")
    show.add_argument("--json", action="store_true")
    show.add_argument("--log", type=Path, default=LOG_PATH)
    commands.add_parser("serve", help="listen on Slack (dry-run unless DRY_RUN=false)")
    args = parser.parse_args()

    if args.command == "serve":
        from .app import serve

        serve(LOG_PATH)
        return
    result = report.summarize(args.log, args.since)
    print(json.dumps(result, indent=2) if args.json else report.render(result))
