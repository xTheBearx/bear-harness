"""The note that the user pinned for each room, and news for its lead.

Who is in a room comes from the hierarchy. Only what the user set for it is
kept here. The note is in the words of the user, so no agent can change it.
"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QObject, Signal

from .room_store import Room, RoomStore
from .task_store import Task

FREE = """\
{name} is free, and no task on your list is. Its last task was {id}:
{text}{came}
If there is more to do, add it to your list and write to {name}. If not, \
nothing has to be done."""


class RoomDesk(QObject):
    """It belongs to the background thread, like the post."""

    changed = Signal(object)  # the rooms of the project, by their leads

    def __init__(self, post) -> None:
        super().__init__()
        self.post = post
        self.rooms: dict[str, Room] = {}
        self._last: dict[str, int] = {}  # the task that an agent has done
        self._news: dict[str, int] = {}  # the message that it is free

    @property
    def _store(self) -> RoomStore:
        return self.post.store.rooms

    def _tell(self) -> None:
        self.changed.emit(dict(self.rooms))

    # --- what the user set ---------------------------------------------------

    def load(self) -> None:
        found = self._store.rooms(self.post.project)
        self.rooms = {room.lead: room for room in found}
        self._last.clear()
        self._news.clear()
        self._tell()

    def move_to_new_store(self) -> None:
        for room in self.rooms.values():
            self._store.save(self.post.project, room)

    def set(self, room: Room) -> None:
        self._store.save(self.post.project, room)
        self.rooms[room.lead] = room
        self._tell()

    def of(self, lead: str) -> Room:
        return self.rooms.get(lead, Room(lead))

    def rename(self, old: str, new: str) -> None:
        self._store.rename(old, new)
        if room := self.rooms.pop(old, None):
            self.rooms[new] = replace(room, lead=new)
        for known in (self._last, self._news):
            if old in known:
                known[new] = known.pop(old)
        self._tell()

    def forget(self, name: str) -> None:
        self._store.forget(name)
        self.rooms.pop(name, None)
        self.let_go(name)
        self._tell()

    # --- an agent without a task ---------------------------------------------

    def task_done(self, name: str, task: Task) -> None:
        """Its lead hears of it at the end of the turn, if nothing is left."""
        self._last[name] = task.id

    def at_work(self, name: str) -> None:
        """It has a task again, so its lead need not hear that it is free."""
        self._last.pop(name, None)
        message = self.post.mail.get(self._news.pop(name, 0))
        if message and message.state == "waits":
            self.post.change(message, "withdrawn", f"{name} has a task again")

    def let_go(self, name: str) -> None:
        """Its turn broke off, which the user sees."""
        self._last.pop(name, None)

    def turn_over(self, name: str) -> None:
        """Start a turn of the lead if this agent has nothing left to do."""
        if self.post.is_expected(name):
            return  # it goes on by itself
        task = self.post.tasks.tasks.get(self._last.pop(name, 0))
        if task and self._is_over(name, task):
            came = f"\nWhat came of it: {task.result}" if task.result else ""
            about = {"id": task.id, "text": task.text, "came": came}
            text = FREE.format(name=name, **about)
            if message := self.post.tell(task.lead, text):
                self._news[name] = message.id

    def _is_over(self, name: str, task: Task) -> bool:
        return (
            self.of(task.lead).tells
            and self.post.tree.above(name)[:1] == [task.lead]
            and not self.post.tasks.of(task.lead, "free")
        )
