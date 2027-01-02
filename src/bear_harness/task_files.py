"""The files that a task claims, and tasks that claim the same ones."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path, PurePosixPath

from .task_store import Task
from .tool_catalog import ToolError

LONGEST_CLAIM = 1000  # characters


def claim(text: str, resolve: Callable[[str], tuple[Path, Path]]) -> str:
    """Files and folders as a task keeps them: paths from the project folder
    with commas between them. ``resolve`` is the one of the project tools.
    Raises ToolError."""
    parts = (part.strip(" \t\r`'\"") for part in re.split("[,\n]", text))
    names = [resolve(part)[1].as_posix() for part in parts if part]
    files = ", ".join(dict.fromkeys(names))
    if len(files) > LONGEST_CLAIM:
        raise ToolError(
            f"Use at most {LONGEST_CLAIM} characters for the files, and name "
            "folders instead."
        )
    return files


def _paths(files: str) -> list[PurePosixPath]:
    return [PurePosixPath(name) for name in files.split(", ") if name]


def shared(one: str, other: str) -> list[str]:
    """What both claim. A folder claims all that is in it."""
    found = []
    for a in _paths(one):
        for b in _paths(other):
            if a.is_relative_to(b):
                found.append(str(a))
            elif b.is_relative_to(a):
                found.append(str(b))
    return list(dict.fromkeys(found))


def clashes(task: Task, tasks: list[Task]) -> dict[int, list[str]]:
    """Other tasks that an agent works on, with the files that both claim."""
    found = {
        t.id: shared(task.files, t.files)
        for t in tasks
        if t.state == "taken" and t.id != task.id
    }
    return {number: files for number, files in found.items() if files}


def all_clashes(tasks: list[Task]) -> dict[int, list[int]]:
    """For each task that is worked on, the others with the same files."""
    return {
        t.id: list(found)
        for t in tasks
        if t.state == "taken" and (found := clashes(t, tasks))
    }
