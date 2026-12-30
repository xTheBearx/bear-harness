"""Bounded reads for the editor. Only the GUI thread touches the document."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from stat import S_ISREG

from PySide6.QtCore import QObject, QThreadPool, Signal

from .file_io import write_bytes
from .tools import decode

MAX_SIZE = 10_000_000


@dataclass(frozen=True)
class Source:
    data: bytes
    text: str
    encoding: str
    newline: str

    @classmethod
    def read(cls, path: Path) -> Source:
        return cls.from_bytes(read_bytes(path))

    @classmethod
    def from_bytes(cls, data: bytes) -> Source:
        if len(data) > MAX_SIZE:
            raise OSError("The file is too large to open here.")
        if b"\0" in data:
            raise OSError("This is not a text file.")
        text, encoding = decode(data)
        newline = "\r\n" if "\r\n" in text else "\n"
        return cls(data, text.replace("\r\n", "\n"), encoding, newline)


def read_bytes(path: Path) -> bytes:
    if not S_ISREG(path.stat().st_mode):
        raise OSError("Choose a regular file.")
    with path.open("rb") as stream:
        data = stream.read(MAX_SIZE + 1)
    if len(data) > MAX_SIZE:
        raise OSError("The file is too large to open here.")
    return data


class Reader(QObject):
    """Deliver a result to the originating pane even if several opens
    overlap."""

    finished = Signal(int, object, object)

    def start(self, ticket: int, path: Path, root: Path) -> None:
        def read() -> None:
            try:
                resolved = path.resolve(strict=True)
                if not resolved.is_relative_to(root):
                    raise OSError("Choose a file in the current project.")
                result = Source.read(resolved)
            except (OSError, RuntimeError) as exc:
                resolved, result = path, exc
            try:
                self.finished.emit(ticket, resolved, result)
            except RuntimeError:
                pass  # The pane closed while a file was being read.

        QThreadPool.globalInstance().start(read)


class Writer(QObject):
    """Keep slow filesystem reads, comparisons and commits out of the event
    loop."""

    finished = Signal(object, object)

    def start(self, path: Path, expected: bytes, data: bytes) -> None:
        def write() -> None:
            error = None
            try:
                actual = read_bytes(path) if path.exists() else None
                if actual is not None and actual != expected:
                    error = actual
                else:
                    write_bytes(path, data)
            except OSError as exc:
                error = exc
            self.finished.emit(data, error)

        QThreadPool.globalInstance().start(write)
