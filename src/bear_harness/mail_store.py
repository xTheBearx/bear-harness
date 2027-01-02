"""Keep messages between agents, and conversations, for 30 days.

They are in one small database in the folder of Bear Harness. Without saving
it is in memory and gone when the program ends. Keys never come here.
"""

from __future__ import annotations

import os
import sqlite3
import time
from dataclasses import dataclass, replace
from pathlib import Path

from .room_store import RoomStore
from .rules import KEPT_DAYS
from .sites import home
from .task_store import TaskStore

DAY = 24 * 60 * 60
# The states of a message, and what the user reads.
STATES = {
    "waits": "Waiting",
    "held": "Held back",
    "going": "On its way",
    "page": "On the page, not sent",
    "sent": "Sent, no answer yet",
    "answered": "Answered",
    "read": "Read",
    "failed": "Failed",
    "unknown": "Not known if it arrived",
    "withdrawn": "Withdrawn",
}
NOTE = "note"  # a kind of message that waits for the next request
ASK = "ask"  # a question of the user to one or more agents
FROM_USER = "user"  # anything else that the user has Bear Harness deliver
TIMED = "timed"  # a request of a schedule, whose number is in ``about``
BY_USER = (FROM_USER, ASK, TIMED)
HANDED = "handover"  # the work of the sender goes to the receiver
MOVING = ("going", "page", "sent")  # handed over, without an end yet
# What a conversation holds, and how each line is headed.
KINDS_OF_LINE = {
    "you": "You",
    "said": "The AI",
    "did": "✓",
    "failed": "✕",
    "problem": "✕ Problem",
    "message": "Message",
    "changed": "Files changed",
    "undone": "Changes undone",
}
_TABLES = """
CREATE TABLE IF NOT EXISTS message (
    id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT, sender TEXT,
    receiver TEXT, text TEXT, kind TEXT, about INTEGER, state TEXT,
    why TEXT, at REAL);
CREATE TABLE IF NOT EXISTS line (
    id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT, agent TEXT,
    kind TEXT, text TEXT, at REAL);
CREATE TABLE IF NOT EXISTS decision (
    id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT, asker TEXT,
    decider TEXT, title TEXT, kind TEXT, allowed INTEGER, reason TEXT,
    detail TEXT, at REAL);
CREATE INDEX IF NOT EXISTS line_agent ON line (project, agent);
"""


@dataclass(frozen=True)
class Message:
    """One message. Changing it makes a new one with the same number."""

    sender: str  # empty for Bear Harness itself, or for the user
    receiver: str  # empty for the user
    text: str
    # "question", "answer", "notice", "request" or one of the kinds above
    kind: str = "question"
    # What an answer, a notice or a hand-over is about. In a question to
    # several agents, the number of the first one. For a schedule, its id.
    about: int = 0
    state: str = "waits"
    why: str = ""  # why it is held back or failed
    at: float = 0.0
    id: int = 0

    @property
    def name(self) -> str:
        return f"m{self.id}"

    @property
    def sent_by(self) -> str:
        """Its sender, as the user reads it."""
        if self.kind == TIMED:
            return "Your schedule"
        own = "You" if self.kind in BY_USER else "Bear Harness"
        return self.sender or own

    @property
    def sent_to(self) -> str:
        return self.receiver or "You"

    @property
    def open(self) -> bool:
        """Whether something can still happen with it."""
        return self.state in ("waits", "held", *MOVING)


@dataclass(frozen=True)
class Line:
    """Something that was said in a conversation with the user."""

    kind: str  # of KINDS_OF_LINE
    text: str
    at: float = 0.0


@dataclass(frozen=True)
class Decision:
    """Who allowed or declined what, and why."""

    asker: str
    decider: str  # empty for the user
    title: str
    kind: str  # of approvals.KINDS
    allowed: bool
    reason: str = ""
    detail: str = ""
    at: float = 0.0


_DECIDED = "asker, decider, title, kind, allowed, reason, detail, at"
_COLUMNS = "sender, receiver, text, kind, about, state, why, at"


def store_file() -> Path:
    return home() / "messages.db"


class Store:
    """Raises sqlite3.Error or OSError if something cannot be saved."""

    def __init__(self, save: bool) -> None:
        self.saves = save
        self._data = self._open() if save else sqlite3.connect(":memory:")
        # What is deleted must not stay readable in the file.
        self._data.execute("PRAGMA secure_delete = ON")
        self._data.executescript(_TABLES)
        self.forget_old()
        self.tasks = TaskStore(self._data)
        self.rooms = RoomStore(self._data)

    @staticmethod
    def _open() -> sqlite3.Connection:
        path = store_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        # Other users of this computer may not read it.
        os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
        return sqlite3.connect(path, timeout=5)

    def close(self) -> None:
        self._data.close()

    def forget_old(self, now: float | None = None) -> None:
        oldest = (now or time.time()) - KEPT_DAYS * DAY
        with self._data:
            self._data.execute("DELETE FROM message WHERE at < ?", (oldest,))
            self._data.execute("DELETE FROM line WHERE at < ?", (oldest,))
            self._data.execute("DELETE FROM decision WHERE at < ?", (oldest,))

    # Messages

    def add(self, project: str, message: Message) -> Message:
        """Save a new message, before anything else happens with it."""
        message = replace(message, at=message.at or time.time())
        values = self._values(message)
        with self._data:
            number = self._data.execute(
                f"INSERT INTO message (project, {_COLUMNS}) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (project, *values),
            ).lastrowid
        return replace(message, id=number)

    def restore(self, project: str, messages: list[Message]) -> None:
        """Take over messages from another store, with their numbers."""
        with self._data:
            self._data.executemany(
                f"INSERT OR IGNORE INTO message (id, project, {_COLUMNS}) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(m.id, project, *self._values(m)) for m in messages],
            )

    def change(self, message: Message) -> None:
        with self._data:
            self._data.execute(
                "UPDATE message SET state = ?, why = ? WHERE id = ?",
                (message.state, message.why, message.id),
            )

    def messages(self, project: str) -> list[Message]:
        found = self._data.execute(
            f"SELECT {_COLUMNS}, id FROM message WHERE project = ? ORDER BY id",
            (project,),
        )
        return [Message(*values) for values in found]

    @staticmethod
    def _values(m: Message) -> tuple:
        return (
            *(m.sender, m.receiver, m.text, m.kind),
            *(m.about, m.state, m.why, m.at),
        )

    # Decisions

    def decide(self, project: str, d: Decision) -> None:
        with self._data:
            self._data.execute(
                f"INSERT INTO decision (project, {_DECIDED}) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (project, *(getattr(d, n) for n in _DECIDED.split(", "))),
            )

    def decisions(self, project: str) -> list[Decision]:
        found = self._data.execute(
            f"SELECT {_DECIDED} FROM decision WHERE project = ? ORDER BY id",
            (project,),
        )
        return [
            Decision(**dict(zip(_DECIDED.split(", "), values, strict=True)))
            for values in found
        ]

    # Conversations

    def note(self, project: str, agent: str, kind: str, text: str) -> None:
        with self._data:
            self._data.execute(
                "INSERT INTO line (project, agent, kind, text, at) "
                "VALUES (?, ?, ?, ?, ?)",
                (project, agent, kind, text, time.time()),
            )

    def lines(
        self, project: str, agent: str, before: float, most: int = 200
    ) -> list[Line]:
        """What was said with an agent before a time, the latest lines."""
        found = self._data.execute(
            "SELECT kind, text, at FROM line WHERE project = ? AND agent = ? "
            "AND at < ? ORDER BY id DESC LIMIT ?",
            (project, agent, before, most),
        )
        return [Line(*values) for values in found][::-1]

    def rename(self, old: str, new: str) -> None:
        """An agent has a new name, in all projects."""
        with self._data:
            for table, column in (
                ("line", "agent"),
                ("message", "sender"),
                ("message", "receiver"),
                ("decision", "asker"),
                ("decision", "decider"),
            ):
                self._data.execute(
                    f"UPDATE {table} SET {column} = ? WHERE {column} = ?",
                    (new, old),
                )

    def forget(self, agent: str) -> None:
        """Delete what was said with an agent, and its messages."""
        with self._data:
            self._data.execute("DELETE FROM line WHERE agent = ?", (agent,))
            self._data.execute(
                "DELETE FROM message WHERE sender = ? OR receiver = ?",
                (agent, agent),
            )
            self._data.execute(
                "DELETE FROM decision WHERE asker = ? OR decider = ?",
                (agent, agent),
            )


def delete_saved() -> None:
    """Delete all that was saved. Raises OSError."""
    for end in ("", "-journal", "-wal", "-shm"):
        path = store_file()
        path.with_name(path.name + end).unlink(missing_ok=True)
