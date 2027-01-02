"""Parts of the window with the copies: which copy, and one of its files."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .copy_files import shown_size
from .copy_merge import CLASH, Answer, Item
from .copy_settle import SettleClash
from .copy_shelf import CopyInfo
from .editor_views import DiffView
from .message_card import clock
from .theme import (
    Combo,
    S,
    button,
    elided,
    label,
    refresh_state,
    row,
    wrapped,
)
from .tools import decode

MISSING = (
    "These folders are repositories of their own, so they are empty in the "
    "copy: {names}."
)


def files(count: int) -> str:
    return f"{count} file{'' if count == 1 else 's'}"


class CopyHead(QWidget):
    """Which copy is shown, and what is known of it."""

    chosen = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.info: CopyInfo | None = None
        self.which = Combo()
        self.which.setAccessibleName("Copy of")
        self.which.currentIndexChanged.connect(lambda _: self.chosen.emit())
        self.facts = elided(dim=True)
        self.folder = button("Show folder", self._show_folder)
        self.folder.setToolTip("Open the copy to try what is in it")
        self.note = wrapped(dim=False)
        refresh_state(self.note, "warn")
        margin = S["dialog-margin"]
        column = QVBoxLayout(self)
        column.setContentsMargins(margin, S["gap-group"], margin, S["gap"])
        column.setSpacing(S["gap"])
        line = row(label("Copy of"), self.which, self.facts, self.folder)
        line.setStretch(2, 1)
        column.addLayout(line)
        column.addWidget(self.note)

    @property
    def id(self) -> str:
        return self.which.currentData() or ""

    def offer(self, titles: dict[str, str], now: str) -> None:
        self.which.blockSignals(True)
        self.which.clear()
        for number, title in titles.items():
            self.which.addItem(title, number)
        self.which.setCurrentIndex(max(self.which.findData(now), 0))
        self.which.blockSignals(False)

    def show_info(self, info: CopyInfo | None) -> None:
        self.info = info
        self.folder.setEnabled(bool(info))
        size = f", {shown_size(info.size)}" if info and info.size else ""
        self.facts.setText(f"Made {clock(info.made)}{size}" if info else "")
        self.facts.setToolTip(str(info.folder) if info else "")
        names = ", ".join(info.missing) if info else ""
        self.note.setText(MISSING.format(names=names) if names else "")
        self.note.setVisible(bool(names))

    def _show_folder(self) -> None:
        folder = QUrl.fromLocalFile(str(self.info.folder))
        QDesktopServices.openUrl(folder)


class CopyView(QStackedWidget):
    """What one file changes in the project."""

    settled = Signal(object, object)  # an Item and its Answer

    def __init__(self) -> None:
        super().__init__()
        self.diff: DiffView | None = None
        self.settle = SettleClash()
        self.settle.settled.connect(self.settled)
        self.words = wrapped("")
        self.words.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.addWidget(self.words)
        self.addWidget(self.settle)

    def _clear(self) -> None:
        if self.diff:
            self.removeWidget(self.diff)
            self.diff.deleteLater()
            self.diff = None

    def say(self, words: str) -> None:
        """Show no file, and say why."""
        self._clear()
        self.words.setText(words)
        self.setCurrentWidget(self.words)

    def show_item(self, item: Item, answer: Answer | None) -> None:
        if item.state == CLASH:
            self._clear()
            self.settle.show_item(item, answer)
            self.setCurrentWidget(self.settle)
        elif words := without_text(item):
            self.say(words)
        else:
            self._clear()
            before, after = decode(item.before)[0], decode(item.after)[0]
            self.diff = DiffView(Path(item.name), before, after)
            self.addWidget(self.diff)
            self.setCurrentWidget(self.diff)


def without_text(item: Item) -> str:
    """What is said of a file whose change cannot be shown."""
    if not item.can_go:
        return "A link, or a repository inside the project."
    if item.binary:
        return "This file is no text, or too long to show."
    if item.before != item.after:
        return ""
    if item.what == "changed":
        return "Only whether the file can be started has changed."
    return f"An empty file, {item.what}."


def lost(names: tuple[str, ...]) -> str:
    """What goes away with a copy."""
    if not names:
        return "Everything in it that Git does not ignore is in the project."
    shown = ", ".join(names[:8]) + (", …" if len(names) > 8 else "")
    verb = "is" if len(names) == 1 else "are"
    return (
        f"{files(len(names))} in it did not go into the project, and {verb} "
        f"lost for good: {shown}."
    )


def ask_to_throw(parent: QWidget, info: CopyInfo, then) -> None:
    """Ask before a copy goes. ``then`` is called with the names of the files
    that the user saw here."""
    names = info.changed
    box = QMessageBox(parent)
    box.setWindowTitle("Throw copy away")
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(f"Throw away the copy of {info.agent}?")
    box.setInformativeText(
        f"{lost(names)}\n\nResults that Git ignores, and commits that were "
        "made in the copy, go too. The project itself stays as it is."
    )
    text = f"Throw away {files(len(names))}" if names else "Throw away"
    away = box.addButton(text, QMessageBox.ButtonRole.DestructiveRole)
    cancel = box.addButton(QMessageBox.StandardButton.Cancel)
    box.setDefaultButton(cancel)
    box.setEscapeButton(cancel)
    away.clicked.connect(lambda: then(list(names)))
    box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    box.open()
