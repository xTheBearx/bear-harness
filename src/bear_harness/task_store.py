"""The saved task lists. They are in the same database as the messages."""

from __future__ import annotations

import time
from dataclasses import astuple, dataclass, replace

from .rules import KEPT_DAYS

# The states of a task, and what the user reads.
TASK_STATES = {"free": "Free", "taken": "At work", "done": "Done"}
_TABLE = """
CREATE TABLE IF NOT EXISTS task (
    id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT, lead TEXT, text TEXT,
    agent TEXT, state TEXT, result TEXT, at REAL,
    files TEXT NOT NULL DEFAULT '');
"""
_FIELDS = "lead, text, agent, state, result, at, files"


@dataclass(frozen=True)
class Task:
    """One line of the list of a lead. Changing it makes a new one with the
    same number."""

    lead: str
    text: str
    agent: str = ""  # who has it, or has done it
    state: str = "free"
    result: str = ""
    at: float = 0.0  # of its last change
    files: str = ""  # that it claims, see task_files
    id: int = 0


class TaskStore:
    """Raises sqlite3.Error if something cannot be saved."""

    def __init__(self, data) -> None:
        self._data = data
        with data:
            data.executescript(_TABLE)
            self._add_files()
            oldest = time.time() - KEPT_DAYS * 24 * 60 * 60
            data.execute("DELETE FROM task WHERE at < ?", (oldest,))

    def _add_files(self) -> None:
        """A list saved by an earlier version has no files."""
        columns = self._data.execute("PRAGMA table_info(task)").fetchall()
        if "files" not in [column[1] for column in columns]:
            self._data.execute(
                "ALTER TABLE task ADD COLUMN files TEXT NOT NULL DEFAULT ''"
            )

    def add(self, project: str, task: Task) -> Task:
        """Save a task, with its number if it has one already."""
        task = replace(task, at=task.at or time.time())
        *values, number = astuple(task)
        with self._data:
            done = self._data.execute(
                f"INSERT INTO task (project, {_FIELDS}, id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (project, *values, number or None),
            )
        return replace(task, id=done.lastrowid)

    def change(self, task: Task) -> None:
        with self._data:
            self._data.execute(
                f"UPDATE task SET ({_FIELDS}) = (?, ?, ?, ?, ?, ?, ?) "
                "WHERE id = ?",
                astuple(task),
            )

    def remove(self, number: int) -> None:
        with self._data:
            self._data.execute("DELETE FROM task WHERE id = ?", (number,))

    def tasks(self, project: str) -> list[Task]:
        found = self._data.execute(
            f"SELECT {_FIELDS}, id FROM task WHERE project = ? ORDER BY id",
            (project,),
        )
        return [Task(*values) for values in found]

    def rename(self, old: str, new: str) -> None:
        """An agent has a new name, in all projects."""
        with self._data:
            for column in ("lead", "agent"):
                self._data.execute(
                    f"UPDATE task SET {column} = ? WHERE {column} = ?",
                    (new, old),
                )

    def forget(self, name: str) -> None:
        """An agent is gone. Its list goes too, in all projects, and what it
        had in others is free again."""
        with self._data:
            self._data.execute("DELETE FROM task WHERE lead = ?", (name,))
            self._data.execute(
                "UPDATE task SET agent = '', state = 'free' "
                "WHERE agent = ? AND state = 'taken'",
                (name,),
            )
            self._data.execute(
                "UPDATE task SET agent = '' WHERE agent = ?", (name,)
            )
