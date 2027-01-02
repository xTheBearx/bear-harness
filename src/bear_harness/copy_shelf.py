"""All copies of one project, those in use and those that were left."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import threading
from dataclasses import dataclass, field
from pathlib import Path

from .copy_files import copy_over, remove_folder, size_of
from .copy_making import PART, Maker
from .project_copy import ProjectCopy
from .record import note
from .sites import copies_home
from .tools import ToolError

GONE = ".gone"  # of the name, while a copy is being removed
CHOSEN = "ignored-files.json"  # what goes into every copy of the project


@dataclass(frozen=True)
class CopyInfo:
    """A copy, as the window shows it."""

    id: str
    agent: str  # who had it last
    made: float
    folder: Path
    missing: tuple[str, ...] = ()
    changed: tuple[str, ...] = ()  # files that are not in the project yet
    problem: str = ""
    size: int = 0  # bytes, if it was measured


def new_id(name: str) -> str:
    """Names of agents can change, so a copy has one of its own."""
    return f"{re.sub(r'[^a-z0-9-]+', '-', name.lower())}-{secrets.token_hex(3)}"


def shelf_of(project: Path) -> Path:
    project = project.resolve()
    key = hashlib.sha256(os.fsencode(str(project))).hexdigest()[:8]
    name = re.sub(r"[^\w-]+", "-", project.name) or "project"
    return copies_home() / f"{name}-{key}"


@dataclass
class Shelf:
    project: Path
    copies: dict[str, ProjectCopy] = field(default_factory=dict)
    broken: list[Path] = field(default_factory=list)
    stop: threading.Event = field(default_factory=threading.Event)
    making: threading.Lock = field(default_factory=threading.Lock)
    dropped: set[str] = field(default_factory=set)  # copies thrown away

    def __post_init__(self) -> None:
        self.folder = shelf_of(self.project)

    def open(self) -> None:
        """Find what is there. What a crash left half made or half removed
        never held anything of value, so it goes."""
        if not self.folder.is_dir():
            return
        for folder in sorted(self.folder.iterdir()):
            if folder.suffix in (PART, GONE):
                try:
                    remove_folder(folder)
                except OSError as e:
                    note("error", f"A folder could not be removed: {e}")
            elif folder.is_dir():
                self._load(folder)

    def _load(self, folder: Path) -> None:
        try:
            self.copies[folder.name] = ProjectCopy(folder)
        except (OSError, ValueError, TypeError) as e:
            note("error", f"A copy could not be read: {type(e).__name__}")
            self.broken.append(folder)

    def get(self, number: str, agent: str) -> ProjectCopy:
        """The copy of an agent, made if it is not there."""
        with self.making:
            return self.copies.get(number) or self._make(number, agent)

    def _make(self, number: str, agent: str) -> ProjectCopy:
        self._create()
        folder = self.folder / number
        more = self.chosen()
        Maker(folder, agent, self.project, more, self.stop).make()
        copy = self.copies[number] = ProjectCopy(folder)
        if number in self.dropped:
            self.dropped.discard(number)
            copy.news.append(
                "I threw your earlier copy away. This one is new and has "
                "nothing of what you changed before."
            )
        return copy

    def _create(self) -> None:
        """Other users of the computer have no business in the copies."""
        copies_home().mkdir(mode=0o700, parents=True, exist_ok=True)
        self.folder.mkdir(exist_ok=True)

    def info(self, copy: ProjectCopy, measure: bool = False) -> CopyInfo:
        about, problem, changed = copy.about, "", []
        try:
            changed = copy.changed()
        except (ToolError, OSError) as e:
            problem = str(e)
        return CopyInfo(
            copy.id,
            about.agent,
            about.made,
            copy.root,
            tuple(about.missing),
            tuple(changed),
            problem,
            size_of(copy.folder) if measure else 0,
        )

    def throw_away(self, number: str) -> None:
        """Raises OSError if files of it are in use."""
        copy = self.copies.get(number)
        if not copy:
            return
        with copy.lock:
            going = copy.folder.with_name(copy.folder.name + GONE)
            copy.folder.rename(going)
            del self.copies[number]
            self.dropped.add(number)
        remove_folder(going)

    def close(self) -> None:
        self.stop.set()
        for copy in self.copies.values():
            copy.cancel.set()

    # --- files that Git ignores -----------------------------------------------

    def chosen(self) -> list[str]:
        """Ignored files that the user wants in every copy. Raises ToolError
        if they cannot be read, as a copy without them may not work."""
        path = self.folder / CHOSEN
        try:
            names = json.loads(path.read_text(encoding="utf-8"))
            return [str(name) for name in names]
        except FileNotFoundError:
            return []  # the user has chosen none
        except (OSError, ValueError, TypeError) as e:
            aside = path.with_name("ignored-files-unreadable.json")
            try:
                path.replace(aside)  # or it would be in the way each time
            except OSError:
                aside = path
            raise ToolError(
                "The ignored files that go into every copy could not be read "
                f"from {aside}: {e}. Choose them again."
            ) from e

    def choose(self, names: list[str]) -> None:
        """Put these files into the copies that are there, and into new ones.
        What a copy has already stays as it is."""
        self._create()
        text = json.dumps(names, indent=2, ensure_ascii=False)
        (self.folder / CHOSEN).write_text(text, encoding="utf-8")
        for copy in self.copies.values():
            there = [n for n in names if os.path.lexists(copy.top / n)]
            with copy.lock:
                for name in there:
                    copy_over(copy.top / name, copy.files / name)
