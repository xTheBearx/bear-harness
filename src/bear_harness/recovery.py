"""Project-local crash recovery stored privately outside the project."""

from __future__ import annotations

import base64
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from PySide6.QtCore import QLockFile, QObject, QTimer, Signal

from .editor_io import MAX_SIZE, Source
from .file_io import write_bytes
from .sites import home
from .tools import is_secret


def _key(path: Path) -> str:
    return sha256(str(path).encode("utf-8", errors="surrogatepass")).hexdigest()


@dataclass(frozen=True)
class Draft:
    path: Path
    source: Source
    text: str


class Recovery(QObject):
    """One writer per project. A single queue orders saves, discards and
    unlocking."""

    found = Signal(object)
    notice = Signal(str)

    def __init__(self, root: Path) -> None:
        super().__init__()
        self.root = root
        self.folder = (home() / "recovery" / _key(root)).resolve()
        if self.folder.is_relative_to(root):
            raise OSError("Recovery storage is inside the project.")
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.folder.chmod(0o700)
        self.lock = QLockFile(str(self.folder / "session.lock"))
        self.lock.setStaleLockTime(
            0
        )  # use process liveness, never the age of a live lock
        if not self.lock.tryLock(0):
            raise OSError("The project may be open in another window.")
        self.pool = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="recovery"
        )
        self.owned: set[Path] = set()
        self.deferred: set[Path] = set()
        self.warned: set[Path] = set()
        self.scanning = True
        self.pending = {}
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.flush)

    def _file(self, path: Path) -> Path:
        return self.folder / (_key(path) + ".draft")

    def scan(self) -> None:
        self.pool.submit(self._scan)

    def _scan(self) -> None:
        drafts = []
        try:
            files = list(self.folder.glob("*.draft"))
        except OSError:
            self.notice.emit(
                "Crash recovery is unavailable. The recovery folder is "
                "unreadable."
            )
            return
        for file in files:
            try:
                draft = self._read_draft(file)
                if draft is not None:
                    drafts.append(draft)
            except (KeyError, TypeError, ValueError, OSError, RuntimeError):
                self.notice.emit("A recovery file could not be read.")
        self.found.emit(drafts)

    def _read_draft(self, file: Path) -> Draft | None:
        """Reject oversized and mismatched drafts before decoding content."""
        if file.is_symlink() or file.stat().st_size > 8 * MAX_SIZE:
            return None
        item = json.loads(file.read_bytes())
        path = self.root / item["name"]
        if (
            path.resolve() != path
            or not path.is_relative_to(self.root)
            or is_secret(path.relative_to(self.root))
            or self._file(path) != file
            or not isinstance(item["text"], str)
            or len(item["text"]) > MAX_SIZE
        ):
            return None
        source = Source.from_bytes(
            base64.b64decode(item["disk"], validate=True)
        )
        return Draft(path, source, item["text"])

    def ready(self, deferred: set[Path]) -> None:
        """No new writes until the previous session's drafts have been
        claimed."""
        self.deferred = deferred
        self.scanning = False
        for path in deferred:
            if self.pending.pop(path, None):
                self._keep_previous(path)
        if self.pending:
            self.timer.start()

    def _keep_previous(self, path: Path) -> None:
        if path not in self.warned:
            self.warned.add(path)
            self.notice.emit(
                f"Keeping the earlier recovery copy of {path.name}. "
                "Save your current edits manually."
            )

    def changed(self, editor) -> None:
        path = editor.path
        if not path.is_relative_to(self.root) or is_secret(
            path.relative_to(self.root)
        ):
            return
        if not editor.dirty:
            self.forget(path)
            return
        if path in self.deferred:
            self._keep_previous(path)
            return
        self.pending[path] = editor
        if not self.scanning and not self.timer.isActive():
            self.timer.start()

    def flush(self) -> None:
        """Copy Qt document data on the GUI thread. Encode and write in the
        worker."""
        self.timer.stop()
        if self.scanning:
            return
        for path, editor in self.pending.items():
            if editor.dirty:
                self.owned.add(path)
                self.pool.submit(
                    self._write,
                    path,
                    editor.disk,
                    editor.document().toRawText(),
                )
        self.pending.clear()

    def _write(self, path: Path, disk: bytes, text: str) -> None:
        try:
            if len(text) > MAX_SIZE or len(disk) > MAX_SIZE:
                raise OSError("The file is too large.")
            item = {
                "name": str(path.relative_to(self.root)),
                "disk": base64.b64encode(disk).decode("ascii"),
                "text": text.replace("\u2029", "\n"),
            }
            file = self._file(path)
            write_bytes(
                file, json.dumps(item, ensure_ascii=False).encode("utf-8")
            )
            file.chmod(0o600)
        except (OSError, UnicodeError) as exc:
            self.notice.emit(
                f"Could not save a recovery copy of {path.name}. {exc}"
            )

    def forget(self, path: Path) -> None:
        self.pending.pop(path, None)
        if not self.pending:
            self.timer.stop()
        if path in self.owned:
            self.owned.remove(path)
            self.pool.submit(self._delete, path)

    def _delete(self, path: Path) -> None:
        try:
            self._file(path).unlink(missing_ok=True)
        except OSError:
            self.notice.emit(
                f"Could not remove the recovery copy of {path.name}."
            )

    def finish(self) -> None:
        self.timer.stop()
        self.pending.clear()
        for path in list(self.owned):
            self.forget(path)
        self.pool.submit(self.lock.unlock)
        self.pool.shutdown(wait=False)
