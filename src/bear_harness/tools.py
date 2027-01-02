"""Implement file edits, searches and shell commands for a project."""

from __future__ import annotations

import asyncio
import json
import os
import re
import signal
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from .approvals import Ask, kind_of_command, kind_of_edit
from .edits import closest as closest
from .edits import fit as fit
from .file_io import write_bytes
from .seen_files import SeenFiles
from .tool_catalog import Tool as Tool
from .tool_catalog import ToolError as ToolError
from .tool_catalog import check_args as check_args
from .tool_catalog import project_tools
from .tool_search import SearchRequest, find_matches
from .tool_search import file_filter as file_filter
from .tool_search import is_secret as is_secret
from .tool_search import pick_lines as pick_lines

SKIP_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    "target",
    "dist",
    "build",
}
MAX_FILE = 5_000_000
MAX_OUTPUT = 1_000_000
SEARCH_TIME = 20  # seconds, for a pattern


@dataclass(eq=False)
class Change:
    """What the AI's turn did to one file. None stands for no file."""

    path: Path
    name: str  # the path from the project folder
    before: bytes | None
    after: bytes | None
    folders: list[Path]  # made for a new file
    undone: bool = False
    told: bool = False  # whether the AI knows it as undone

    def switch(self) -> None:
        """Undo the change, or make it again. Raises OSError."""
        data = self.after if self.undone else self.before
        if data is None:
            self.path.unlink(missing_ok=True)
            for folder in self.folders:
                if folder.is_dir() and not any(folder.iterdir()):
                    folder.rmdir()
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            write_bytes(self.path, data)
        self.undone = not self.undone

    def expected(self) -> bool:
        """Whether the file is as it was before or after this change, so nothing
        newer is lost."""
        now = self.path.read_bytes() if self.path.exists() else None
        return now in (self.before, self.after)


def decode(data: bytes) -> tuple[str, str]:
    """Text and its encoding. Older source files are often Latin-1, not
    UTF-8."""
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("latin-1"), "latin-1"


def numbered(name: str, first: int, part: list[str], total: int) -> str:
    return (
        f"{name}, lines {first}-{first + len(part) - 1} of {total}:\n"
        + "\n".join(part)
    )


class ProjectTools:
    def __init__(self, root: Path, ui, seen: SeenFiles | None = None) -> None:
        self.root = root.resolve()
        self.ui = ui
        self.where = ""  # said of a change, if this is not the project itself
        self.seen = seen or SeenFiles()
        self.changes: dict[Path, Change] = {}  # what this turn has done so far
        # Names of the files saved since the last reset.
        self.saved: list[str] = []

    def take_changes(self) -> list[Change]:
        """The files changed since this was last called."""
        changes, self.changes = self.changes, {}
        return [c for c in changes.values() if c.before != c.after]

    def noticed(self, path: str, before: bytes | None) -> None:
        """An agent changed this file with tools of its own. Raises nothing,
        as it is done already."""
        full = (self.root / path).resolve()
        if not full.is_relative_to(self.root):
            return
        try:
            after = full.read_bytes() if full.exists() else None
        except OSError:
            return  # the chat lists the edit, only without what it changed
        name = full.relative_to(self.root).as_posix()
        change = Change(full, name, before, after, [])
        self.changes.setdefault(full, change).after = after
        self.saved.append(name)

    def all(self) -> list[Tool]:
        return project_tools(self)

    def _resolve(self, path: str) -> tuple[Path, Path]:
        """Return the real path and its project-relative form, refusing anything
        outside."""
        if "\0" in path or (
            os.name == "nt" and ":" in path.removeprefix(self.root.drive)
        ):
            raise ToolError(f"Bad path: {path!r}")
        full = (
            self.root / path
        ).resolve()  # follows symlinks, so they cannot escape
        if not full.is_relative_to(self.root):
            raise ToolError(f"{path} is outside the project folder.")
        return full, full.relative_to(self.root)

    def _load(self, full: Path, rel: Path) -> str:
        if not full.is_file():
            raise ToolError(
                f"No such file: {rel.as_posix()}. To create a new file, "
                f"use write_file."
            )
        if full.stat().st_size > MAX_FILE:
            raise ToolError(f"{rel.as_posix()} is too large.")
        data = full.read_bytes()
        if b"\0" in data:
            raise ToolError(f"{rel.as_posix()} is not a text file.")
        return decode(data)[0]

    def _walk(self, start: Path):
        if start.is_file():
            yield start
            return
        for folder, dirs, files in os.walk(start):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            for name in sorted(files):
                yield Path(folder, name)

    def names(self) -> list[str]:
        """All project files, as paths from the project folder."""
        return [
            f.relative_to(self.root).as_posix() for f in self._walk(self.root)
        ]

    async def list_files(self, path: str = ".", files: str = "") -> str:
        full, rel = self._resolve(path)
        if not full.is_dir():
            raise ToolError(f"No such folder: {rel.as_posix()}")
        fits = file_filter(files)
        found = (f.relative_to(self.root) for f in self._walk(full))
        names = [f.as_posix() for f in found if fits(f)]
        shown = names[:1000]
        if len(names) > len(shown):
            shown.append(f"... and {len(names) - len(shown)} more")
        return "\n".join(shown) or ("No matches." if files else "(empty)")

    async def content(self, path: str) -> tuple[str, list[str]]:
        """A file's name and lines, for the website. Asks first if it may hold
        secrets."""
        full, rel = self._resolve(path)
        if is_secret(rel):
            refusal = await self.ui.approve(
                Ask(
                    f"Send {rel.as_posix()} to the website? It may hold "
                    "secrets.",
                    kind="secret",
                )
            )
            if refusal:
                raise ToolError(refusal)
        return rel.as_posix(), self._load(full, rel).splitlines()

    async def read_file(self, path: str, start: int = 1, count: int = 0) -> str:
        name, lines = await self.content(path)
        self.seen.saw(name, lines)
        first = max(start, 1)
        part = (
            lines[first - 1 : first - 1 + count]
            if count > 0
            else lines[first - 1 :]
        )
        return numbered(name, first, part, len(lines))

    async def search_files(
        self, text: str, path: str = ".", *args, **options
    ) -> str:
        """Search text under path, with files, context and regex options.

        Bind positional and named tool arguments via the same request model
        as the isolated worker, preserving the public tool argument order.
        """
        query = SearchRequest(text, path, *args, **options)
        if not query.regex:
            return await asyncio.to_thread(find_matches, self, query)
        return await self._pattern_search(asdict(query))

    async def _pattern_search(self, what: dict) -> str:
        proc = await self._search_worker()
        try:
            request = json.dumps(what | {"root": str(self.root)}).encode()
            out, problem = await asyncio.wait_for(
                proc.communicate(request), SEARCH_TIME
            )
        except TimeoutError:
            raise ToolError(
                "The search took too long. Use a simpler pattern, plain "
                "text or fewer files."
            ) from None
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        if proc.returncode:
            raise ToolError(f"The search failed: {_printed(problem)[-300:]}")
        answer = json.loads(out)
        if "error" in answer:
            raise ToolError(answer["error"])
        return answer["found"]

    async def _search_worker(self):
        return await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            f"{__package__}.search",
            cwd=Path(__file__).parents[
                1
            ],  # never the project, whose files could be run then
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )

    def find(self, text: str, path: str, *args, **options) -> str:
        """Synchronous worker entry point for a serialized search request."""
        return find_matches(self, SearchRequest(text, path, *args, **options))

    @staticmethod
    def _encode(full, name, before, after) -> bytes:
        encoding = "utf-8" if before is None else decode(full.read_bytes())[1]
        try:
            return after.encode(encoding)
        except UnicodeEncodeError as e:
            raise ToolError(
                f"{name} is stored as Latin-1, which has no "
                f"{after[e.start]!r}. Use another one."
            ) from None

    async def _save(
        self, full: Path, rel: Path, before: str | None, after: str
    ) -> str:
        name = rel.as_posix()
        if ".git" in (p.casefold() for p in rel.parts):
            raise ToolError("Files inside .git cannot be changed.")
        if before == after:
            return f"{name} already has that content."
        data = self._encode(full, name, before, after)
        verb = "Create" if before is None else "Change"
        change = (full, before or "", after)
        kind = kind_of_edit(full, rel, after)
        title = f"{verb} {name}{self.where}?"
        # What was allowed for a copy is not allowed for the project.
        always = "edit in copy" if self.where else "edit"
        refusal = await self.ui.approve(
            Ask(title, always_key=always, change=change, kind=kind)
        )
        if refusal:
            raise ToolError(refusal)
        # The user may have edited the file while deciding; never overwrite
        # that.
        if (self._load(full, rel) if full.exists() else None) != before:
            raise ToolError(f"{name} changed in the meantime. Read it again.")
        self._commit_change(full, name, data)
        self.seen.wrote(name, before, after)
        return f"{name} saved."

    def _commit_change(self, full: Path, name: str, data: bytes) -> None:
        old = full.read_bytes() if full.exists() else None
        folders = [p for p in full.parents if not p.exists()]
        full.parent.mkdir(parents=True, exist_ok=True)
        write_bytes(full, data)
        first = self.changes.setdefault(
            full, Change(full, name, old, data, folders)
        )
        first.after = data
        self.saved.append(name)

    async def edit_file(self, path: str, old: str, new: str) -> str:
        full, rel = self._resolve(path)
        before = self._load(full, rel)
        crlf = "\r\n" in before
        text = before.replace("\r\n", "\n")
        old, new = old.replace("\r\n", "\n"), new.replace("\r\n", "\n")
        found = text.count(old) if old else 0
        after = (
            text.replace(old, new)
            if found == 1
            else None
            if found
            else fit(text, old, new)
        )
        if after is None:
            raise ToolError(
                f"@@old occurs {found} times in {rel.as_posix()}; it must "
                f"occur exactly once. "
                "Copy the text exactly as it is in the file, with more "
                "lines if needed." + ("" if found else closest(text, old))
            )
        # Mixed line endings would change on lines the edit never touched, so
        # refuse those.
        if crlf and text.replace("\n", "\r\n") != before:
            raise ToolError(
                f"{rel.as_posix()} mixes line endings; use write_file instead."
            )
        return await self._save(
            full, rel, before, after.replace("\n", "\r\n") if crlf else after
        )

    async def write_file(self, path: str, content: str) -> str:
        full, rel = self._resolve(path)
        if full.is_dir():
            raise ToolError(f"{rel.as_posix()} is a folder.")
        before = self._load(full, rel) if full.exists() else None
        if before is not None:
            self.seen.check(rel.as_posix(), before)
        after = content.replace("\r\n", "\n")
        if after and not after.endswith("\n"):
            after += "\n"
        if before and "\r\n" in before:
            after = after.replace("\n", "\r\n")
        return await self._save(full, rel, before, after)

    async def run_command(self, command: str, timeout: int = 120) -> str:
        kind = kind_of_command(command, self.root)
        refusal = await self.ui.approve(
            Ask(f"Run this command{self.where}?", command, kind=kind)
        )
        if refusal:
            raise ToolError(refusal)
        return await run_shell(command, self.root, min(max(timeout, 1), 1800))


async def _collect_output(proc, out) -> None:
    while part := await proc.stdout.read(65536):
        out.extend(part)
        del out[:-MAX_OUTPUT]  # errors are usually at the end
    await proc.wait()


async def run_shell(command: str, cwd: Path, timeout: float) -> str:
    proc = await asyncio.create_subprocess_shell(
        command,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=os.name != "nt",
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    out = bytearray()

    completed = False
    try:
        await asyncio.wait_for(_collect_output(proc, out), timeout)
        completed = True
    except TimeoutError:
        raise ToolError(
            f"Stopped: still running after {timeout} seconds. Its output "
            f"so far:\n{_printed(out)}"
        ) from None
    finally:  # also runs when the user presses Ctrl+C
        # On POSIX a child can keep the output pipe open after its shell exits.
        # Stop that group too, but never target a completed Windows process.
        if not completed and (os.name != "nt" or proc.returncode is None):
            await kill_tree(proc)
    return f"Exit code {proc.returncode}\n" + _printed(out)


def _printed(out: bytes | bytearray) -> str:
    try:
        text = out.decode("utf-8")
    except (
        UnicodeDecodeError
    ):  # older Windows programs use the console's own encoding
        text = out.decode("oem" if os.name == "nt" else "latin-1", "replace")
    return tidy(text)


def tidy(text: str) -> str:
    """Leave out what a console does not keep on show: colours, progress and
    repeated lines."""
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text).replace("\r\n", "\n")
    lines, times = [], 1
    for line in [
        *(x.rstrip("\r").rpartition("\r")[2] for x in text.split("\n")),
        None,
    ]:
        if lines and line == lines[-1] and line.strip():
            times += 1
            continue
        if times > 2:
            lines.append(f"[the line above came {times} times]")
        elif times == 2:
            lines.append(lines[-1])
        times = 1
        if line is not None:
            lines.append(line)
    return "\n".join(lines)


async def kill_tree(proc: asyncio.subprocess.Process) -> None:
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass  # it has ended already
    await proc.wait()
