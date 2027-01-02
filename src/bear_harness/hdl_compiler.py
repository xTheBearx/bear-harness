"""Configure hcomp, run bounded commands and analyze project sources."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import tempfile
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from .hdl_diagnostics import Problem, count
from .hdl_index import Index, Together
from .record import note
from .sites import home
from .tools import ToolError, decode, kill_tree, tidy

STANDARDS = {
    "93": "VHDL-93",
    "02": "VHDL-2002",
    "08": "VHDL-2008",
    "19": "VHDL-2019",
}
CHECK_TIME = 30
RUN_TIME = 60
LONGEST_COMMAND = 30_000  # Windows takes 32,767 characters


@dataclass
class HdlSettings:
    hcomp: str = ""  # where the program is; "" for none
    standard: str = "08"
    check_edits: bool = True

    @staticmethod
    def file() -> Path:
        return home() / "hdl.json"

    @classmethod
    def load(cls) -> HdlSettings:
        try:
            data = json.loads(cls.file().read_text(encoding="utf-8"))
            defaults = asdict(cls())
            known = {
                k: v
                for k, v in data.items()
                if k in defaults and type(v) is type(defaults[k])
            }
        except (OSError, ValueError, AttributeError):
            return cls()
        settings = cls(**known)
        if settings.standard not in STANDARDS:
            settings.standard = cls.standard
        return settings

    def save(self) -> None:
        self.file().parent.mkdir(parents=True, exist_ok=True)
        self.file().write_text(
            json.dumps(asdict(self), indent=2), encoding="utf-8"
        )


def _ask(path: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [path, *args],
        capture_output=True,
        timeout=30,
        stdin=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )


def program_version(path: str) -> str:
    """What the program calls itself. Raises ValueError if it is not hcomp."""
    program = Path(path)
    if not program.is_absolute() or not program.is_file():
        raise ValueError(f"There is no program at {path}.")
    try:
        said = _ask(path, "--version").stdout.decode("utf-8", "replace").strip()
    except (OSError, subprocess.SubprocessError) as e:
        raise ValueError(f"{program.name} could not be started: {e}.") from e
    if not said.startswith("hdl-compile "):
        raise ValueError(
            f"{program.name} is not hcomp, the program of hdl-compile."
        )
    return said.split("\n")[0]


def has_server(path: str) -> bool:
    """Whether it can also be an MCP server, as versions after 0.1.5 can."""
    try:
        return _ask(path, "mcp", "--help").returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False  # one that does not answer cannot serve either


async def _collect(proc, take) -> None:
    rest = b""
    while part := await proc.stdout.read(65536):
        *lines, rest = (rest + part).split(b"\n")
        rest = rest[-10_000:]
        for line in lines:
            if not take(line.decode("utf-8", "replace")):
                return
    if rest:
        take(rest.decode("utf-8", "replace"))
    await proc.wait()


class Compiler:
    """Manage compiler processes and project files shared by HDL tools."""

    def __init__(
        self, settings: HdlSettings, files, ui, keep: Callable[[str], int]
    ) -> None:
        self.settings = settings
        self.keep = keep  # puts a text away for the tool read_output
        self.files = files  # ProjectTools
        self.root: Path = files.root
        self.ui = ui
        self.index = Index(self.root)

    async def _launch(self, args):
        if sum(len(a) + 3 for a in args) > LONGEST_COMMAND:
            raise ToolError("Too many files belong to this for one command.")
        try:
            return await asyncio.create_subprocess_exec(
                self.settings.hcomp,
                *args,
                cwd=self.root,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                start_new_session=os.name != "nt",
                creationflags=subprocess.CREATE_NO_WINDOW
                if os.name == "nt"
                else 0,
            )
        except OSError as e:
            raise ToolError(
                f"hcomp could not be started: {e}. "
                "Its place is set in Settings."
            ) from e

    async def _hcomp(
        self, args: list[str], timeout: float, take: Callable[[str], bool]
    ) -> tuple[int | None, bool]:
        """Stream hcomp lines and return its exit code and timeout status.

        The exit code is None when the process was terminated."""
        proc = await self._launch(args)
        late, code = False, None
        try:
            await asyncio.wait_for(_collect(proc, take), timeout)
            code = proc.returncode
        except TimeoutError:
            late = True  # the callers tell of it
        finally:
            if proc.returncode is None:
                await kill_tree(proc)
        return code, late

    @staticmethod
    def _file_args(together: Together) -> list[str]:
        out = [a for folder in together.folders for a in ("-I", folder)]
        for library, names in together.libraries:
            out += [
                "--work",
                library,
                *(f"./{n}" if n.startswith("-") else n for n in names),
            ]
        return out

    async def _refresh(self) -> None:
        def work() -> None:
            self.index.refresh(self.files.names())

        await asyncio.to_thread(work)

    def _text(self, name: str) -> str:
        return decode((self.root / name).read_bytes())[0]

    async def _analyze(self, together: Together) -> list[Problem]:
        if why := self.index.foreign(together.names):
            raise ToolError(f"Not checked: {why}.")
        started = time.monotonic()
        said: list[str] = []
        with tempfile.TemporaryDirectory(prefix="bear-harness-") as folder:
            answer = Path(folder, "answer.json")
            data = await self._diagnostics(answer, together, said)
        out = self._project_problems(data)
        spent = time.monotonic() - started
        note(
            "tool",
            f"hcomp analyzed {count(len(together.names), 'file')} "
            f"in {spent:.1f} s",
        )
        return out

    async def _diagnostics(self, answer, together, said):
        args = [
            "analyze",
            "--std",
            self.settings.standard,
            "--json",
            str(answer),
        ]
        _, late = await self._hcomp(
            args + self._file_args(together),
            CHECK_TIME,
            lambda x: said.append(x) or True,
        )
        if late:
            raise ToolError(f"The check took more than {CHECK_TIME} seconds.")
        try:
            return json.loads(answer.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ToolError(
                f"hcomp gave no answer: {tidy(chr(10).join(said))[:500]}"
            ) from None

    def _project_problems(self, data):
        out = []
        for d in data.get("diagnostics", []):
            name = os.path.relpath(self.root / d["file"], self.root).replace(
                "\\", "/"
            )
            if (
                name in self.index.sources
            ):  # nothing of other files goes to the website
                place = d.get("line") or 1, d.get("column") or 1
                is_error = d.get("severity") != "warning"
                out.append(
                    Problem(name, *place, is_error, d.get("message", ""))
                )
        return out

    def _line(self, name: str, line: int) -> str:
        try:
            return self._text(name).split("\n")[line - 1]
        except (OSError, IndexError):
            return ""  # the file has changed since it was compiled

    async def _lines_run(self, record: str) -> dict[tuple[str, int], int]:
        """How often each line with a statement ran."""
        out: dict[tuple[str, int], int] = {}
        if not Path(record).is_file():
            return out
        answer = Path(f"{record}.info")
        await self._hcomp(
            ["coverage", "export", "--lcov", str(answer), record],
            20,
            lambda _: True,
        )
        name = ""
        text = (
            answer.read_text(encoding="utf-8", errors="replace")
            if answer.is_file()
            else ""
        )
        for line in text.splitlines():
            kind, _, value = line.partition(":")
            if kind == "SF":
                name = os.path.relpath(self.root / value, self.root).replace(
                    "\\", "/"
                )
            elif kind == "DA":
                number, times = map(int, value.split(",")[:2])
                out[name, number] = out.get((name, number), 0) + times
        return out
