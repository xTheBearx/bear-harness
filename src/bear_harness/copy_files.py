"""Write, measure and remove the files of copies and of the project."""

from __future__ import annotations

import os
import shutil
import stat
from collections.abc import Mapping
from pathlib import Path

from .tools import Change, ToolError

STALE = "{name} changed in the meantime. Look at it again first."
RUN = stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH


def file_bytes(path: Path) -> bytes | None:
    return path.read_bytes() if path.is_file() else None


def put(changes: list[Change], modes: Mapping[Path, str], top: Path) -> None:
    """Write all of these files, or leave everything as it was."""
    done: list[Change] = []
    try:
        for change in changes:
            there = os.path.lexists(change.path) and change.before is None
            if there or file_bytes(change.path) != change.before:
                raise ToolError(STALE.format(name=change.name))
            change.undone = True  # and now it is made again
            done.append(change)
            change.switch()
            if change.after is None:
                _tidy(change.path, top)
            else:
                _may_run(change.path, modes[change.path] == "100755")
    except (ToolError, OSError):
        for change in reversed(done):
            if not change.undone:
                change.switch()
        raise


def _tidy(path: Path, top: Path) -> None:
    """Git knows no empty folders, so one goes with its last file."""
    for folder in path.parents:
        if folder == top:
            return
        try:
            folder.rmdir()
        except OSError:
            return  # something else is in it


def _may_run(path: Path, wanted: bool) -> None:
    """Whether a file is a program to start."""
    mode = path.stat().st_mode
    if os.name == "nt" or bool(mode & stat.S_IXUSR) == wanted:
        return
    path.chmod(mode | (mode & 0o444) >> 2 if wanted else mode & ~RUN)


def size_of(folder: Path) -> int:
    """The room it takes. What it shares with the project counts there."""
    total = 0
    for place, _, names in os.walk(folder):
        for name in names:
            try:
                info = os.lstat(os.path.join(place, name))
            except OSError:
                continue  # gone in the meantime
            total += info.st_size if info.st_nlink == 1 else 0
    return total


def shown_size(size: int) -> str:
    for unit in ("bytes", "KB", "MB"):
        if size < 1000:
            return f"{size:.0f} {unit}"
        size /= 1000
    return f"{size:.1f} GB"


def remove_folder(folder: Path) -> None:
    """Git marks its files as read-only, and Windows then keeps them."""
    for place, _, names in os.walk(folder):
        for name in names:
            path = os.path.join(place, name)
            if os.name == "nt" and not os.path.islink(path):
                os.chmod(path, stat.S_IWRITE)
    shutil.rmtree(folder)


def copy_over(source: Path, target: Path) -> None:
    """Copy a file or a folder that is not there yet. Links stay links."""
    if os.path.lexists(target):
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir() and not source.is_symlink():
        shutil.copytree(source, target, symlinks=True)
    else:
        shutil.copy2(source, target, follow_symlinks=False)
