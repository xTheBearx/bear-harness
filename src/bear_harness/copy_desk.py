"""The copies of the open project, for the agents and for the window.

It belongs to the background thread. The work itself is done by helpers, so a
large project keeps nobody waiting.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from .agent_copy import listed
from .copy_files import size_of
from .copy_merge import Answer, Item
from .copy_shelf import Shelf
from .project_copy import ProjectCopy
from .tools import Change, ToolError

AT_WORK = "{name} is at work in this copy. Wait until it is done, or stop it."


@dataclass(frozen=True)
class Seat:
    """Where an agent works, if it is not in the project folder itself."""

    id: str  # of its copy
    name: str  # of the agent


@dataclass(frozen=True)
class Ignored:
    """Something that Git ignores in the project."""

    name: str
    size: int
    chosen: bool


class CopyDesk(QObject):
    known = Signal(object)  # the CopyInfos of the open project
    told = Signal(object)  # one CopyInfo that is new or has changed
    gone = Signal(str)  # the id of a copy that was thrown away
    reviewed = Signal(str, object)  # an id and its Items
    brought = Signal(str, object)  # an id and the Changes in the project
    undone = Signal(str, object)  # the same, when they were taken back
    ignored = Signal(object)  # a list of Ignored
    refused = Signal(str, str)  # an id, and why something was not done

    def __init__(self, backend) -> None:
        super().__init__()
        self.backend = backend
        self.shelf: Shelf | None = None

    # --- the project ----------------------------------------------------------

    async def open(self, project: Path) -> None:
        self.close()
        self.shelf = shelf = Shelf(project)
        await asyncio.to_thread(shelf.open)
        copies = list(shelf.copies.values())
        infos = [await asyncio.to_thread(shelf.info, c) for c in copies]
        self.known.emit(infos)
        for folder in shelf.broken:
            self.backend.fail(
                f"A copy of this project could not be read. It is left as it "
                f"is: {folder}"
            )

    def close(self) -> None:
        """Stop what is being done. Any thread may call this."""
        if self.shelf:
            self.shelf.close()

    def find(self, number: str) -> ProjectCopy | None:
        return self.shelf.copies.get(number) if self.shelf else None

    # --- for the agents -------------------------------------------------------

    def set_seat(self, driver, seat: Seat | None) -> None:
        """Where an agent works from its next request on."""

        def work() -> None:
            self.backend.runner(driver).seat = seat

        self.backend._call(work)

    async def ready(self, seat: Seat, ui) -> ProjectCopy:
        """The copy of an agent. Raises ToolError if it cannot be made, as
        then the agent must not touch the project instead."""
        if copy := self.find(seat.id):
            return copy
        ui.hint("Making its own copy of the project")
        try:
            args = (self.shelf.get, seat.id, seat.name)
            copy = await asyncio.to_thread(*args)
        except OSError as e:
            raise ToolError(f"The copy could not be made: {e}") from e
        ui.activity("Made its own copy of the project", str(copy.root))
        self.look(seat.id)
        return copy

    def _user_of(self, number: str) -> str:
        """The agent that is at work in this copy, if there is one."""
        for runner in self.backend._runners.values():
            if runner.turn and runner.seat and runner.seat.id == number:
                return runner.seat.name
        return ""

    # --- for the window -------------------------------------------------------

    def ask(self, work, number: str, *args) -> None:
        """Do something with a copy in the background."""
        self.backend.submit(self._safely(work, number, *args))

    async def _safely(self, work, number: str, *args) -> None:
        try:
            await work(number, *args)
        except (ToolError, OSError) as e:
            self.refused.emit(number, str(e))

    def _free(self, number: str) -> ProjectCopy:
        if name := self._user_of(number):
            raise ToolError(AT_WORK.format(name=name))
        if not (copy := self.find(number)):
            raise ToolError("This copy is not there any more.")
        return copy

    def look(self, number: str, measure: bool = False) -> None:
        self.ask(self._look, number, measure)

    async def _look(self, number: str, measure: bool) -> None:
        if copy := self.find(number):
            info = await asyncio.to_thread(self.shelf.info, copy, measure)
            self.told.emit(info)

    def measure(self, number: str) -> None:
        self.look(number, True)

    def review(self, number: str) -> None:
        self.ask(self._review, number)

    async def _review(self, number: str) -> None:
        if copy := self.find(number):
            items = await asyncio.to_thread(copy.review)
            self.reviewed.emit(number, items)

    def bring(
        self, number: str, items: list[Item], answers: dict[str, Answer]
    ) -> None:
        self.ask(self._bring, number, items, answers)

    async def _bring(self, number: str, items, answers) -> None:
        copy = self._free(number)
        changes = await asyncio.to_thread(copy.bring, items, answers)
        names = listed([i.name for i in items])
        copy.news.append(f"I brought your work on {names} into the project.")
        if settled := [i.name for i in items if i.state != "ready"]:
            copy.news.append(
                f"{listed(settled)} had other changes there too. Your copy "
                "has the result now, so read it again before you change it."
            )
        self._others_see(changes)
        await self._after(number, self.brought, changes)

    def _others_see(self, changes: list[Change]) -> None:
        """Agents in the project folder do not know these texts."""
        if self.backend.workspace:
            self.backend.workspace.forget([c.name for c in changes])

    def undo(self, number: str) -> None:
        self.ask(self._undo, number)

    async def _undo(self, number: str) -> None:
        copy = self._free(number)
        changes = await asyncio.to_thread(copy.undo)
        copy.news.append(
            "I took that back: the project and your copy are as they were "
            "before I brought your work in."
        )
        self._others_see(changes)
        await self._after(number, self.undone, changes)

    async def _after(self, number: str, done, changes: list[Change]) -> None:
        """Say that the project changed, once it is known what is left."""
        try:
            await self._review(number)
            await self._look(number, False)
        finally:
            done.emit(number, changes)

    def throw_away(self, number: str, known: list[str]) -> None:
        """``known`` are the changed files that the user was shown."""
        self.ask(self._throw_away, number, known)

    async def _throw_away(self, number: str, known: list[str]) -> None:
        copy = self._free(number)
        changed = []
        if copy.files.is_dir():
            changed = await asyncio.to_thread(copy.changed)
        if set(changed) - set(known):
            await self._look(number, False)
            raise ToolError(
                "More files were changed in this copy since you looked. Look "
                "at them first."
            )
        await asyncio.to_thread(self.shelf.throw_away, number)
        self.gone.emit(number)

    def rename(self, number: str, name: str) -> None:
        self.ask(self._rename, number, name)

    async def _rename(self, number: str, name: str) -> None:
        if copy := self.find(number):
            copy.rename(name)
            await self._look(number, False)

    # --- files that Git ignores -----------------------------------------------

    def list_ignored(self, number: str) -> None:
        self.ask(self._list_ignored, number)

    async def _list_ignored(self, number: str) -> None:
        copy = self.find(number)
        if not copy:
            return
        chosen = self.shelf.chosen()

        def measured() -> list[Ignored]:
            names = list(dict.fromkeys([*copy.ignored(), *chosen]))
            return [self._ignored(copy.top, n, n in chosen) for n in names]

        self.ignored.emit(await asyncio.to_thread(measured))

    @staticmethod
    def _ignored(top: Path, name: str, chosen: bool) -> Ignored:
        path = top / name
        size = size_of(path) if path.is_dir() else 0
        if path.is_file():
            size = path.stat().st_size
        return Ignored(name, size, chosen)

    def choose_ignored(self, number: str, names: list[str]) -> None:
        self.ask(self._choose_ignored, number, names)

    async def _choose_ignored(self, number: str, names: list[str]) -> None:
        for one in self.shelf.copies:
            self._free(one)
        await asyncio.to_thread(self.shelf.choose, names)
        await self._look(number, True)
