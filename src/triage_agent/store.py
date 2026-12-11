"""SQLite state: which messages were handled, and which threads await an answer.

Safe to share across Slack's handler threads.
"""

import sqlite3
import threading
from pathlib import Path


class Store:
    def __init__(self, path: Path | str):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS messages (
                channel TEXT, ts TEXT, outcome TEXT, PRIMARY KEY (channel, ts));
            CREATE TABLE IF NOT EXISTS pending (
                channel TEXT, thread_ts TEXT, author TEXT, rounds INTEGER,
                PRIMARY KEY (channel, thread_ts));
            """
        )
        # A claim with no outcome means the last run died mid-message. One process per database.
        self._db.execute("DELETE FROM messages WHERE outcome IS NULL")

    def _run(self, sql: str, *args) -> tuple[list, int]:
        """Execute and fetch under one lock. Returns (rows, rowcount)."""
        with self._lock:
            cursor = self._db.execute(sql, args)
            return cursor.fetchall(), cursor.rowcount

    def claim(self, channel: str, ts: str) -> bool:
        """Atomically take a message. False means it was already taken."""
        sql = "INSERT OR IGNORE INTO messages (channel, ts) VALUES (?, ?)"
        return self._run(sql, channel, ts)[1] == 1

    def finish(self, channel: str, ts: str, outcome: str) -> None:
        self._run(
            "UPDATE messages SET outcome = ? WHERE channel = ? AND ts = ?", outcome, channel, ts
        )

    def release(self, channel: str, ts: str) -> None:
        """Give a claim back after a failure so a redelivery can retry."""
        self._run("DELETE FROM messages WHERE channel = ? AND ts = ?", channel, ts)

    def ask(self, channel: str, thread_ts: str, author: str) -> int:
        """Record one more clarifying question on a thread and return the round number."""
        sql = (
            "INSERT INTO pending VALUES (?, ?, ?, 1) "
            "ON CONFLICT (channel, thread_ts) DO UPDATE SET rounds = rounds + 1 "
            "RETURNING rounds"
        )
        return self._run(sql, channel, thread_ts, author)[0][0][0]

    def pending(self, channel: str, thread_ts: str) -> tuple[str, int] | None:
        """Return (author, rounds) for a thread awaiting an answer."""
        sql = "SELECT author, rounds FROM pending WHERE channel = ? AND thread_ts = ?"
        rows = self._run(sql, channel, thread_ts)[0]
        return rows[0] if rows else None

    def resolve(self, channel: str, thread_ts: str) -> None:
        self._run("DELETE FROM pending WHERE channel = ? AND thread_ts = ?", channel, thread_ts)
