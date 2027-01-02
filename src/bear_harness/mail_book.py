"""Who is there, the messages between them and how each one stands.

It belongs to the background thread. Every change is saved before anything
else happens, and then told to the window.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, replace
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from .hierarchy import Place, Tree
from .mail_store import (
    BY_USER,
    MOVING,
    NOTE,
    Line,
    Message,
    Store,
    delete_saved,
)
from .record import note
from .rules import Rules, load_rules
from .tools import ToolError


@dataclass(frozen=True)
class Member:
    """An agent as the others see it."""

    name: str
    task: str = ""  # with its role
    runs_on: str = ""
    driver: object = None  # of its chat; None while that is not open
    place: Place = Place()  # in the hierarchy
    copy: str = ""  # the id of its own copy of the project, if it uses one


class MailBook(QObject):
    posted = Signal(object)  # a Message that is new or has changed
    loaded = Signal(object)  # all messages of the project
    met = Signal(object)  # the driver of a chat that got its first request
    earlier = Signal(object, object)  # a driver, and the Lines from before

    def __init__(self, backend) -> None:
        super().__init__()
        self.backend = backend
        self.rules = Rules(save=False)
        self.store: Store | None = None
        self.project = ""
        self.members: dict[str, Member] = {}
        self.tree = Tree({})
        self.mail: dict[int, Message] = {}

    def ask(self, work, *args) -> None:
        """Do something in the background thread."""
        self.backend._call(self._safely, work, *args)

    def _safely(self, work, *args) -> None:
        try:
            work(*args)
        except (sqlite3.Error, OSError) as e:
            self.backend.fail(f"Messages could not be saved: {e}")

    # --- saving --------------------------------------------------------------

    def start(self) -> None:
        self.rules, _ = load_rules()
        try:
            self.store = Store(self.rules.save)
        except (sqlite3.Error, OSError) as e:
            self.store = Store(False)
            self.backend.fail(
                f"Conversations and messages are not saved this time: {e}"
            )

    def stop(self) -> None:
        if self.store:
            self.store.close()
            self.store = None

    def set_rules(self, rules: Rules) -> None:
        """Use other limits. Without saving, what was saved is deleted."""
        self.rules = rules
        if rules.save == self.store.saves:
            return
        if not rules.save:
            self.store.close()
            self.store = Store(False)
            delete_saved()
        else:
            self.store = Store(True)
        self.store.restore(self.project, list(self.mail.values()))

    def keep(self, driver, kind: str, text: str) -> None:
        """Save what was said in a chat with the user."""
        if self.store and self.project and (name := self.name_of(driver)):
            self._safely(self.store.note, self.project, name, kind, text)

    def look_back(self, driver, name: str, before: float) -> None:
        """Find what was said with an agent before its chat started."""
        if lines := self.lines_of(name, before):
            self.earlier.emit(driver, lines)

    def lines_of(self, name: str, before: float, *besides) -> list[Line]:
        """What was said and done with an agent, the oldest first, without
        these kinds of messages."""
        lines = self.store.lines(self.project, name, before)
        lines += [
            Line("message", f"{m.sent_by} to {m.sent_to}: {m.text}", m.at)
            for m in self.mail.values()
            if m.at < before
            and (m.sender or m.kind in BY_USER)
            and m.kind not in besides
            and name in (m.sender, m.receiver)
        ]
        return sorted(lines, key=lambda line: line.at)

    def forget(self, name: str) -> None:
        """An agent was removed, and what was said with it goes too."""
        self.store.forget(name)
        self.mail = {
            n: m
            for n, m in self.mail.items()
            if name not in (m.sender, m.receiver)
        }
        self.loaded.emit(list(self.mail.values()))

    def rename(self, old: str, new: str) -> None:
        self.store.rename(old, new)
        for number, m in self.mail.items():
            self.mail[number] = replace(
                m,
                sender=new if m.sender == old else m.sender,
                receiver=new if m.receiver == old else m.receiver,
            )
        self.loaded.emit(list(self.mail.values()))

    # --- who is there --------------------------------------------------------

    def set_team(self, members: list[Member]) -> None:
        self.members = {m.name.casefold(): m for m in members}
        self.tree = Tree({m.name: m.place for m in members})
        for message in self.open_mail():
            if message.state != "held" and not self.member(message.receiver):
                self._gone(message)

    def _gone(self, message: Message) -> None:
        self.change(
            message, "failed", f"{message.receiver} is not there any more"
        )

    def member(self, name: str) -> Member | None:
        return self.members.get(name.strip().lstrip("@").casefold())

    def name_of(self, driver) -> str:
        found = (m.name for m in self.members.values() if m.driver is driver)
        return next(found, "") if driver else ""

    def others(self, name: str) -> list[Member]:
        return [m for m in self.members.values() if m.name != name]

    # --- messages ------------------------------------------------------------

    def set_project(self, project: Path) -> None:
        if str(project) == self.project:
            return
        self.project = str(project)
        self.mail = {m.id: m for m in self.store.messages(self.project)}
        for message in self.open_mail():
            if message.kind in ("request", NOTE):
                # Nobody waits for it now, or the agent is told all anew.
                self.change(message, "withdrawn")
            elif message.state in MOVING:
                # It may have arrived, so only the user can send it again.
                self.change(message, "unknown")
            else:
                self.change(message, "held", "restart")
        self.loaded.emit(list(self.mail.values()))

    def open_mail(self) -> list[Message]:
        return [m for m in self.mail.values() if m.open]

    def add(self, message: Message) -> Message:
        """Raises ToolError if it cannot be saved. Then nothing is sent."""
        try:
            message = self.store.add(self.project, message)
        except (sqlite3.Error, OSError) as e:
            raise ToolError(f"The message could not be saved: {e}") from e
        self.mail[message.id] = message
        note("message", f"{message.name}: {message.kind}, {message.state}")
        self.posted.emit(message)
        return message

    def change(self, message: Message, state: str, why: str = "") -> None:
        message = replace(message, state=state, why=why)
        self.mail[message.id] = message
        self.posted.emit(message)
        self._safely(self.store.change, message)
