"""Atomic saves shared by the text editor, assistant edits and undo."""

from pathlib import Path

from PySide6.QtCore import QIODevice, QSaveFile


def write_bytes(path: Path, data: bytes) -> None:
    # Write beside the file and commit only once every byte is on disk. Never
    # truncate the original in place when the temporary file cannot be created.
    target = QSaveFile(str(path))
    if not target.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(target.errorString())
    if target.write(data) != len(data):
        target.cancelWriting()
        raise OSError(target.errorString())
    if not target.commit():
        raise OSError(target.errorString())
