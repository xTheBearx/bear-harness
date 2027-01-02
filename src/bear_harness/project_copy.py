"""An agent's own copy of a project, and the way between the two.

What an agent does in its copy stays there. Changes of the project come into
the copy where they meet nothing of the agent. Changes of the copy go into the
project only when the user says so, file by file.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from .copy_files import STALE, file_bytes, put
from .copy_making import About, ignored_names, take_project, write_about
from .copy_merge import CLASH, Answer, Item, Merge
from .copy_snapshots import Side, Snapshots
from .git_process import GitError
from .tools import Change, ToolError

GONE = "This copy is not there any more: {folder}"


@dataclass
class Brought:
    """What the last step into the project did, so that it can be undone."""

    changes: list[Change]
    base: str
    copy: str  # the files of the copy before
    now: str  # and after


@dataclass(frozen=True)
class Update:
    """What came from the project into a copy."""

    names: list[str]
    clashes: list[str]


class ProjectCopy:
    """All work on one copy. It is done by one thread at a time."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.files = folder / "files"
        self.cancel = threading.Event()
        self.shots = Snapshots(folder / "base.git", self.cancel)
        self.lock = threading.RLock()
        self.last: Brought | None = None
        self.news: list[str] = []  # what its agent has to be told
        self.about = self._read()
        self.top = Path(self.about.root)
        place = Path(self.about.project).relative_to(self.top).as_posix()
        self.place = "" if place == "." else f"{place}/"
        self.shots.unlock()

    def _read(self) -> About:
        text = (self.folder / "about.json").read_text(encoding="utf-8")
        return About(**json.loads(text))

    @property
    def id(self) -> str:
        return self.folder.name

    @property
    def root(self) -> Path:
        """What stands for the project folder in this copy."""
        return self.files / self.place

    def rename(self, agent: str) -> None:
        self.about.agent = agent
        write_about(self.folder, self.about)

    # --- where both stand -----------------------------------------------------

    def _mine(self) -> str:
        if not self.files.is_dir():
            raise ToolError(GONE.format(folder=self.files))
        return self.shots.take(self.files, "copy")

    def _theirs(self) -> str:
        return take_project(self.shots, self.top, self.place)

    def changed(self) -> list[str]:
        """The files that the project would lose if this copy went away."""
        with self.lock, told():
            mine, base = self._mine(), self.shots.base
            found = self.shots.changes(base, mine)
            if not found:
                return []
            sides = self.shots.entries(self._theirs())
            return [p for p, (_, s) in found.items() if sides.get(p) != s]

    def review(self) -> list[Item]:
        """What the agent changed, and what would become of it now."""
        with self.lock, told():
            merge = Merge(self.shots, self.shots.base)
            return merge.items(self._theirs(), self._mine(), self.place)

    def ignored(self) -> list[str]:
        """What Git ignores in the project, so that it is not in the copy."""
        with self.lock, told():
            self._theirs()
            return ignored_names(self.shots, self.top)

    def patch(self, names: list[str] | None = None) -> str:
        """The agent's changes as text, without those of secret files."""
        with self.lock, told():
            args = ("diff", "--no-color", "--no-ext-diff", "--no-textconv")
            args += (self.shots.base, self._mine(), "--")
            files = [self.place + n for n in names] if names else []
            return self.shots.git(
                *args, *files, allow_truncated=True
            ).data.decode("utf-8", "replace")

    # --- from the project into the copy ---------------------------------------

    def update(self) -> Update:
        """Take over what changed in the project, unless the agent changed the
        same lines. That waits until the user brings its changes in."""
        with self.lock, told():
            self.last = None
            base, mine, theirs = self.shots.base, self._mine(), self._theirs()
            news = self.shots.changes(base, theirs)
            own = self.shots.changes(base, mine) if news else {}
            into, known, clashes = {}, {}, []
            merge = Merge(self.shots, base)
            for path, (old, new) in news.items():
                state, side = "", new
                if path in own:
                    state, side = merge.join(old, new, own[path][1])
                if state == CLASH:
                    clashes.append(path)
                    continue
                known[path] = new
                if side != (own[path][1] if path in own else old):
                    into[path] = side
            self._switch(mine, into)
            self.shots.base = self.shots.altered(base, known)
            return Update(self._named(into), self._named(clashes))

    def _named(self, paths) -> list[str]:
        """Names from the project folder, of the files in it."""
        place = self.place
        return [p.removeprefix(place) for p in paths if p.startswith(place)]

    def _switch(self, mine: str, into: Mapping[str, Side | None]) -> str:
        tree = self.shots.altered(mine, into)
        if tree != mine:
            self.shots.fill(tree, self.files, "copy")
        return tree

    # --- from the copy into the project ---------------------------------------

    def bring(
        self, items: list[Item], answers: Mapping[str, Answer]
    ) -> list[Change]:
        """Put these files into the project, all or none of them. They have to
        be as they were shown. Raises ToolError or OSError."""
        with self.lock, told():
            base, mine, theirs = self.shots.base, self._mine(), self._theirs()
            self._check(items, mine, theirs)
            results = {
                i.path: self._settled(i, answers.get(i.path)) for i in items
            }
            changes = self._write(items, results)
            now = self._switch(mine, results)
            self.shots.base = self.shots.altered(base, results)
            self.last = Brought(changes, base, mine, now)
            return changes

    def _check(self, items: list[Item], mine: str, theirs: str) -> None:
        here, there = self.shots.entries(mine), self.shots.entries(theirs)
        for item in items:
            same = here.get(item.path) == item.theirs
            if not same or there.get(item.path) != item.ours:
                raise ToolError(STALE.format(name=item.name))

    def _settled(self, item: Item, answer: Answer | None) -> Side | None:
        if item.can_go:
            return item.result
        if item.state != CLASH or not answer:
            raise ToolError(f"Decide first what becomes of {item.name}.")
        if answer.choice != "text":
            return getattr(item, answer.choice, None)  # None deletes it
        mode = (item.ours or item.theirs).mode
        return Side(mode, self.shots.save(answer.text))

    def _write(
        self, items: list[Item], results: Mapping[str, Side | None]
    ) -> list[Change]:
        sides = [s for i in items for s in (i.ours, results[i.path]) if s]
        texts = self.shots.read(s.oid for s in sides)
        changes, modes = [], {}
        for item in items:
            new = results[item.path]
            if item.ours != new:
                changes.append(self._change(item, new, texts))
                modes[changes[-1].path] = new.mode if new else ""
        # A file can take the place of a folder, so the old ones go first.
        changes.sort(key=lambda c: c.after is not None)
        put(changes, modes, self.top)
        return changes

    def _change(self, item: Item, new: Side | None, texts: dict) -> Change:
        full = self._target(item)
        folders = [p for p in full.parents if not p.exists()]
        before = texts[item.ours.oid] if item.ours else None
        after = texts[new.oid] if new else None
        return Change(full, item.name, before, after, folders)

    def _target(self, item: Item) -> Path:
        full = self.top / item.path
        inside = full.parent.resolve() == full.parent
        if not inside or ".git" in item.path.casefold().split("/"):
            raise ToolError(
                f"{item.name} is behind a link, so it has to be brought in by "
                "hand."
            )
        return full

    def undo(self) -> list[Change]:
        """Take back the last step into the project."""
        with self.lock, told():
            last = self.last
            if not last:
                raise ToolError("There is nothing to undo any more.")
            for change in last.changes:
                if file_bytes(change.path) != change.after:
                    raise ToolError(
                        f"{change.name} changed again after this, so nothing "
                        "was undone."
                    )
            if self._mine() != last.now:
                raise ToolError("The copy changed since, so this cannot go.")
            for change in reversed(last.changes):
                change.switch()
            self.shots.fill(last.copy, self.files, "copy")
            self.shots.base, self.last = last.base, None
            return last.changes


class told:
    """Say what went wrong in a way that the window and the AI can show."""

    def __enter__(self) -> None:
        pass

    def __exit__(self, _kind, error, _trace) -> None:
        if isinstance(error, GitError):
            raise ToolError(f"Git could not do this: {error}") from error
