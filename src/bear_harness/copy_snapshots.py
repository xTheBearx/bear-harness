"""Snapshots of a folder, byte for byte, in a Git store of their own.

The store belongs to one copy of a project. Nothing is ever written to the
repository of the project itself, and a project without one works as well.
"""

from __future__ import annotations

import os
import tempfile
import threading
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from . import git_process
from .git_process import Result

LONG = 900  # seconds, for a large project
MOST = 512 * 1024 * 1024  # bytes that are read at once
LINK, MODULE = "120000", "160000"  # kinds of entries that are no files
_SETTINGS = """\
[core]
\tautocrlf = false
\tsafecrlf = false
\tlongpaths = true
\tfsmonitor = false
[gc]
\tauto = 0
"""
# What the project says about line ends and filters must not change a byte.
_ATTRIBUTES = "* -text -filter -ident -working-tree-encoding\n"


@dataclass(frozen=True)
class Side:
    """One version of a file. None stands for no file."""

    mode: str
    oid: str


Sides = dict[str, Side | None]


@dataclass
class Snapshots:
    store: Path
    cancel: threading.Event

    def git(self, *args: str, root: Path | None = None, **options) -> Result:
        """Run Git on the store. ``index`` names the list of files to use."""
        places = {"GIT_DIR": str(self.store), "GIT_LITERAL_PATHSPECS": "1"}
        if index := options.pop("index", ""):
            places["GIT_INDEX_FILE"] = str(self.store / f"index-{index}")
        if root:
            places["GIT_WORK_TREE"] = str(root)
        budget = git_process.Budget(self.cancel, time.monotonic() + LONG)
        policy = git_process.OutputPolicy(places=places, **options)
        return git_process.command(root or self.store, args, budget, policy)

    def create(self, ignored: str) -> None:
        """``ignored`` are rules for Git besides those in the project."""
        self.store.mkdir(parents=True)
        budget = git_process.Budget(self.cancel, time.monotonic() + LONG)
        args = ("init", "--bare", "--quiet", "--template=")
        args += ("--object-format=sha1", ".")
        git_process.command(self.store, args, budget)
        with open(self.store / "config", "a", encoding="utf-8") as config:
            config.write(_SETTINGS)
        info = self.store / "info"
        info.mkdir(exist_ok=True)
        (info / "attributes").write_text(_ATTRIBUTES, encoding="utf-8")
        exclude = info / "exclude"
        exclude.write_text(ignored, "utf-8", "surrogateescape")

    def unlock(self) -> None:
        """A program that was killed can leave these behind."""
        for lock in self.store.glob("*.lock"):
            lock.unlink(missing_ok=True)

    # --- trees ----------------------------------------------------------------

    def take(
        self,
        root: Path,
        index: str,
        forced: Iterable[str] = (),
        place: str = ".",
    ) -> str:
        """Save all files under a place that Git does not ignore. Those in
        ``forced`` are saved all the same. Returns the tree."""
        self.git("add", "--all", "--", place, root=root, index=index)
        present = [n for n in forced if os.path.lexists(root / n)]
        if present:
            with self._given("\0".join(present).encode()) as names:
                self.git(
                    *("add", "--force", "--pathspec-file-nul"),
                    f"--pathspec-from-file={names}",
                    root=root,
                    index=index,
                )
        return self.git("write-tree", index=index).text.strip()

    def fill(self, tree: str, root: Path, index: str) -> None:
        """Make the saved files of a folder those of a tree."""
        self.git("read-tree", "-u", "--reset", tree, root=root, index=index)

    def changes(self, old: str, new: str) -> dict[str, tuple]:
        """The two Sides of each file that differs."""
        args = ("diff-tree", "-r", "-z", "--raw", "--no-renames", old, new)
        words = self.git(*args, limit=MOST).data.split(b"\0")
        found = {}
        for head, name in zip(words[::2], words[1::2], strict=False):
            one, two, old_id, new_id, _ = head.decode()[1:].split(" ")
            found[os.fsdecode(name)] = (_side(one, old_id), _side(two, new_id))
        return found

    def entries(self, tree: str) -> dict[str, Side]:
        data = self.git("ls-tree", "-r", "-z", tree, limit=MOST).data
        found = {}
        for line in filter(None, data.split(b"\0")):
            head, _, name = line.partition(b"\t")
            mode, _, oid = head.decode().split(" ")
            found[os.fsdecode(name)] = Side(mode, oid)
        return found

    def altered(self, tree: str, sides: Mapping[str, Side | None]) -> str:
        """A tree like this one, with other versions of some files."""
        if not sides:
            return tree
        self.git("read-tree", tree, index="other")
        gone = [f"0 {'0' * 40}\t{n}" for n, s in sides.items() if not s]
        there = [f"{s.mode} {s.oid}\t{n}" for n, s in sides.items() if s]
        # A file can take the place of a folder, so the old ones go first.
        for lines in filter(None, (gone, there)):
            with self._given(os.fsencode("\0".join([*lines, ""]))) as source:
                args = ("update-index", "-z", "--replace", "--index-info")
                self.git(*args, index="other", source=source)
        return self.git("write-tree", index="other").text.strip()

    @property
    def base(self) -> str:
        """What the copy and the project had in common last."""
        return self.git("rev-parse", "refs/bear/base").text.strip()

    @base.setter
    def base(self, tree: str) -> None:
        self.git("update-ref", "refs/bear/base", tree)

    # --- files ----------------------------------------------------------------

    def sizes(self, oids: Iterable[str]) -> dict[str, int]:
        wanted = list(dict.fromkeys(oids))
        if not wanted:
            return {}
        with self._given("\n".join([*wanted, ""]).encode()) as source:
            out = self.git("cat-file", "--batch-check", source=source).text
        rows = (line.split(" ") for line in out.splitlines())
        return {oid: int(size) for oid, _, size in rows}

    def read(self, oids: Iterable[str]) -> dict[str, bytes]:
        """What is in these versions."""
        wanted = list(dict.fromkeys(oids))
        if not wanted:
            return {}
        with self._given("\n".join([*wanted, ""]).encode()) as source:
            data = self.git("cat-file", "--batch", source=source, limit=MOST)
        found, at, data = {}, 0, data.data
        while at < len(data):
            end = data.index(b"\n", at)
            oid, _, size = data[at:end].decode().split(" ")
            found[oid] = data[end + 1 : end + 1 + int(size)]
            at = end + 2 + int(size)
        return found

    def save(self, data: bytes) -> str:
        with self._given(data) as path:
            args = ("hash-object", "-w", "--no-filters", "--", str(path))
            return self.git(*args).text.strip()

    def merge(self, ours: bytes, base: bytes, theirs: bytes):
        """Both changes in one text, and whether they get in each other's
        way. None if this is no text."""
        if any(b"\0" in text for text in (ours, base, theirs)):
            return None, True
        with (
            self._given(ours) as one,
            self._given(base) as two,
            self._given(theirs) as three,
        ):
            names = ("In the project", "Before both", "In the copy")
            labels = [word for name in names for word in ("-L", name)]
            files = map(str, (one, two, three))
            done = self.git(
                *("merge-file", "-p", "-q", *labels, *files),
                accepted=tuple(range(128)),
                limit=MOST,
            )
        return done.data, done.code > 0

    def _given(self, data: bytes) -> _Given:
        return _Given(self.store, data)


class _Given:
    """A file with something for Git, as long as it is needed."""

    def __init__(self, folder: Path, data: bytes) -> None:
        self.folder, self.data = folder, data

    def __enter__(self) -> Path:
        handle, name = tempfile.mkstemp(prefix="given-", dir=self.folder)
        self.path = Path(name)
        with open(handle, "wb") as file:
            file.write(self.data)
        return self.path

    def __exit__(self, *_exc) -> None:
        self.path.unlink(missing_ok=True)


def _side(mode: str, oid: str) -> Side | None:
    return Side(mode, oid) if mode.strip("0") else None
