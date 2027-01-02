"""Make the copy of a project that an agent works in."""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import git_process
from .copy_files import copy_over, remove_folder, shown_size
from .copy_snapshots import LONG, MODULE, Snapshots
from .git_process import GitError, Result
from .tools import SKIP_DIRS, ToolError

PART = ".part"  # of the name, while a copy is being made
LIMIT = 64 * 1024 * 1024  # bytes of a list of files
SPARE = 500_000_000  # bytes that stay free on the disk
CONFIG = """
[include]
\tpath = "{path}"
[core]
\tbare = false
\tfsmonitor = false
\tlongpaths = true
"""


@dataclass
class About:
    """What is saved of a copy beside its files."""

    agent: str
    project: str
    root: str  # of the repository, or the project itself
    made: float = 0.0
    missing: list[str] = field(default_factory=list)  # inner repositories


def write_about(folder: Path, about: About) -> None:
    draft = folder / "about.new"
    draft.write_text(json.dumps(asdict(about), indent=2), encoding="utf-8")
    os.replace(draft, folder / "about.json")


class Source:
    """The project as it is, which is only read."""

    def __init__(self, project: Path, cancel: threading.Event) -> None:
        self.project, self.cancel = project.resolve(), cancel
        self.root = self.project
        found = self.git("rev-parse", "--show-toplevel", accepted=(0, 128))
        self.is_repo = not found.code
        if self.is_repo:
            self.root = Path(_line(found)).resolve()
            ignored = ("check-ignore", "--quiet", "--", str(self.project))
            inner = self.root != self.project
            if inner and not self.git(*ignored, accepted=(0, 1)).code:
                self.is_repo, self.root = False, self.project
        elif "not a git repository" not in found.warning:
            raise GitError(found.warning or "This project cannot be read.")
        place = self.project.relative_to(self.root).as_posix()
        self.place = "" if place == "." else f"{place}/"

    def git(self, *args: str, folder: Path | None = None, **options) -> Result:
        budget = git_process.Budget(self.cancel, time.monotonic() + LONG)
        policy = git_process.OutputPolicy(**options)
        return git_process.command(folder or self.root, args, budget, policy)

    def ignored(self) -> str:
        """What is left out besides what the project itself says."""
        if not self.is_repo:
            names = sorted(SKIP_DIRS - {".git"})
            return "".join(f"{name}/\n" for name in names)
        path = _line(self.git("rev-parse", "--git-path", "info/exclude"))
        try:
            return (self.root / path).read_text("utf-8", "surrogateescape")
        except FileNotFoundError:
            return ""  # Git works without this file


def _line(result: Result) -> str:
    return os.fsdecode(result.data.removesuffix(b"\n"))


def _tracked(top: Path, place: str, cancel: threading.Event) -> list[str]:
    """Files of the repository that a look at the folder would miss: those
    that are ignored, and those outside of the project folder."""
    budget = git_process.Budget(cancel, time.monotonic() + LONG)
    only = () if place else ("--ignored", "--exclude-standard")
    found = git_process.command(
        top,
        ("ls-files", "--cached", *only, "-z"),
        budget,
        git_process.OutputPolicy(accepted=(0, 128), limit=LIMIT),
    )
    names = found.data.split(b"\0") if not found.code else []
    return [os.fsdecode(name) for name in names if name]


def take_project(shots: Snapshots, top: Path, place: str) -> str:
    """Save the project as it is on the disk now. Of a repository around it,
    only the files that Git knows are of interest."""
    forced = _tracked(top, place, shots.cancel)
    if place:
        options = {"root": top, "index": "project"}
        shots.git("add", "--update", "--", ".", **options)
    return shots.take(top, "project", forced, place or ".")


def ignored_names(shots: Snapshots, top: Path) -> list[str]:
    args = ("ls-files", "--others", "--ignored", "--exclude-standard")
    args += ("--directory", "--no-empty-directory", "-z")
    out = shots.git(*args, root=top, index="project", limit=LIMIT)
    return sorted(os.fsdecode(n) for n in out.data.split(b"\0") if n)


@dataclass
class Maker:
    """Makes a copy. It only gets its name once it is whole."""

    folder: Path
    agent: str
    project: Path
    more: Iterable[str] = ()  # ignored files that the user wants in it
    cancel: threading.Event = field(default_factory=threading.Event)

    def make(self) -> None:
        """Raises ToolError or OSError."""
        part = self.folder.with_name(self.folder.name + PART)
        if part.exists():
            remove_folder(part)
        part.mkdir(parents=True)
        try:
            self._fill(part)
            part.rename(self.folder)
        except BaseException as e:
            shutil.rmtree(part, ignore_errors=True)
            if isinstance(e, GitError):
                raise ToolError(f"Git could not make the copy: {e}") from e
            raise

    def _fill(self, part: Path) -> None:
        source = Source(self.project, self.cancel)
        shots = Snapshots(part / "base.git", self.cancel)
        shots.create(source.ignored())
        _check_room(shots, source, part)
        tree = take_project(shots, source.root, source.place)
        shots.base = tree
        files = part / "files"
        files.mkdir()
        if source.is_repo:
            _copy_history(source, files)
        shots.fill(tree, files, "copy")
        (files / source.place).mkdir(parents=True, exist_ok=True)
        for name in self.more:
            if os.path.lexists(source.root / name):
                copy_over(source.root / name, files / name)
        about = About(self.agent, str(source.project), str(source.root))
        about.made = time.time()
        entries = shots.entries(tree).items()
        about.missing = [n for n, side in entries if side.mode == MODULE]
        write_about(part, about)


def _check_room(shots: Snapshots, source: Source, part: Path) -> None:
    """The files are there twice: to work on, and to compare with."""
    args = ("ls-files", "--others", "--exclude-standard", "-z", "--")
    args += (source.place or ".",)
    out = shots.git(*args, root=source.root, index="project", limit=LIMIT)
    need = 0
    for name in filter(None, out.data.split(b"\0")):
        try:
            need += 2 * os.lstat(source.root / os.fsdecode(name)).st_size
        except OSError:
            continue  # gone in the meantime
    free = shutil.disk_usage(part).free
    if need + SPARE > free:
        raise ToolError(
            f"A copy of this project needs about {shown_size(need)}, and only "
            f"{shown_size(free)} are free on the disk."
        )


def _copy_history(source: Source, files: Path) -> None:
    """Give the copy a repository of its own, with the same commits, branches
    and settings. What an agent does there changes nothing in the other."""
    store = files / ".git"
    args = ("clone", "--quiet", "--mirror", "--template=", "--")
    source.git(*args, str(source.root), str(store))
    source.git("config", "--remove-section", "remote.origin", folder=store)
    common = _line(source.git("rev-parse", "--git-common-dir"))
    config = (source.root / common / "config").resolve().as_posix()
    with open(store / "config", "a", encoding="utf-8") as file:
        file.write(CONFIG.format(path=config.replace('"', '\\"')))
    (store / "info").mkdir(exist_ok=True)
    exclude = store / "info" / "exclude"
    exclude.write_text(source.ignored(), "utf-8", "surrogateescape")
    source.git("update-ref", "-d", "refs/stash", folder=files)
    _same_branch(source, files)


def _same_branch(source: Source, files: Path) -> None:
    branch = source.git("symbolic-ref", "--quiet", "HEAD", accepted=(0, 1))
    if not branch.code:
        name = _line(branch)
        source.git("symbolic-ref", "HEAD", name, folder=files)
    args = ("rev-parse", "--verify", "--quiet", "HEAD")
    head = source.git(*args, accepted=(0, 1))
    if head.code:
        return  # there is no commit yet
    if branch.code:
        args = ("update-ref", "--no-deref", "HEAD", _line(head))
        source.git(*args, folder=files)
    source.git("read-tree", "HEAD", folder=files)
