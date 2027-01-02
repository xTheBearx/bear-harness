"""A short log on disk for when the program breaks.

It holds the kinds of what the program did and of what went wrong, and where in
the program that was. Names of files, addresses, contents and what an error says
never get into it, as any of them can be private.
"""

from __future__ import annotations

import sys
import threading
import time
import traceback
from pathlib import Path

from .sites import home

LARGEST = 256 * 1024  # bytes in one file, and there are two at most
START, END = "opened", "closed"


def folder() -> Path:
    return home() / "diagnostics"


def _steps(trace) -> str:
    """Where in this program it was. Other programs' files are left out."""
    own = Path(__file__).parent
    return " < ".join(
        f"{Path(step.filename).stem}:{step.lineno} {step.name}"
        for step in reversed(traceback.extract_tb(trace))
        if Path(step.filename).parent == own
    )


class Diagnostics:
    """Nothing is written before ``begin``. A full disk stops it quietly."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._file: Path | None = None
        self._last = ""

    def begin(self, version: str) -> None:
        self._file = folder() / "log.txt"
        before = self._ending()
        self._write(START, f"{version} on {sys.platform}")
        if before:
            self._write("before", before)

    def _ending(self) -> str:
        """What the run before was doing, if it did not come to its end."""
        try:
            lines = self._file.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError):
            return ""  # there is no log yet, or none that tells anything
        words = lines[-1].split(" ", 2)[-1] if lines else END
        if words == END:
            return ""
        return f"stopped without an end, or is still open. Last: {words}"

    def did(self, kind: str) -> None:
        """One thing of this kind. The same again adds nothing."""
        if kind != self._last:
            self._last = kind
            self._write(kind)

    def failed(self, kind: type[BaseException], trace) -> None:
        self._last = ""
        self._write("failure", f"{kind.__name__} at {_steps(trace)}")

    def end(self) -> None:
        self._write(END)
        self._file = None

    def _write(self, kind: str, facts: str = "") -> None:
        with self._lock:
            if not (file := self._file):
                return
            when = time.strftime("%Y-%m-%d %H:%M:%S")
            try:
                file.parent.mkdir(parents=True, exist_ok=True)
                if file.exists() and file.stat().st_size > LARGEST - 2000:
                    file.replace(file.with_name("log-before.txt"))
                with file.open("a", encoding="utf-8") as out:
                    out.write(f"{when} {kind} {facts}".rstrip()[:1500] + "\n")
            except OSError:
                self._file = None  # a full disk must not stop the program


diagnostics = Diagnostics()
