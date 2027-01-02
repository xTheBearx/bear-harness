"""Fields for the role of an agent and for the one it reports to."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import QLineEdit, QVBoxLayout, QWidget

from .roles import ROLES
from .theme import Combo, S, wrapped

NONE, OWN = "No role", "A role of your own…"
YOU = "You"


def stacked(widget: QWidget, *parts: QWidget) -> None:
    column = QVBoxLayout(widget)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(S["gap-tight"])
    for part in parts:
        column.addWidget(part)


class RoleField(QWidget):
    """One of the ready roles, or a sentence of the user."""

    edited = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.list = Combo()
        self.list.setAccessibleName("Role")
        self.list.addItems([NONE, *ROLES, OWN])
        for index, words in enumerate(ROLES.values(), 1):
            self.list.setItemData(index, words, Qt.ItemDataRole.ToolTipRole)
        self.own = QLineEdit(
            placeholderText="Such as: You keep the change log up to date."
        )
        self.own.setAccessibleName("Your own role")
        self.own.setToolTip(
            "Say what its work is, as you would tell it. A role allows "
            "nothing by itself."
        )
        self.note = wrapped()
        stacked(self, self.list, self.own, self.note)
        self.setFocusProxy(self.list)
        self.list.currentIndexChanged.connect(self._changed)
        self.own.textChanged.connect(lambda _text: self.edited.emit())
        self._changed()

    def _changed(self, _index: int = 0) -> None:
        name = self.list.currentText()
        self.own.setVisible(name == OWN)
        self.note.setVisible(name in ROLES)
        self.note.setText(ROLES.get(name, ""))
        self.edited.emit()

    def role(self) -> str:
        name = self.list.currentText()
        if name == OWN:
            return " ".join(self.own.text().split())
        return name if name in ROLES else ""

    def show_role(self, role: str) -> None:
        blockers = [QSignalBlocker(self.list), QSignalBlocker(self.own)]
        self.own.setText("" if role in ROLES else role)
        self.list.setCurrentText(role if role in ROLES else OWN)
        if not role:
            self.list.setCurrentIndex(0)
        for blocker in blockers:
            blocker.unblock()
        self._changed()


class LeadField(QWidget):
    """Who an agent reports to."""

    chosen = Signal(str)  # by the user: a name, or "" for the user

    def __init__(self) -> None:
        super().__init__()
        self.list = Combo()
        self.list.setAccessibleName("Reports to")
        self.note = wrapped()
        self.words: Callable[[str], str] = lambda _lead: ""
        stacked(self, self.list, self.note)
        self.setFocusProxy(self.list)
        self.list.currentIndexChanged.connect(self._say)
        self.list.activated.connect(lambda _i: self.chosen.emit(self.lead()))

    def _say(self, _index: int = 0) -> None:
        words = self.words(self.lead()) if self.list.count() else ""
        self.note.setText(words)
        self.note.setVisible(bool(words))

    def lead(self) -> str:
        return self.list.currentData() or ""

    def offer(self, names: list[str], now: str) -> None:
        """Show these agents and the user, with the one it is now."""
        known = [self.list.itemData(i) for i in range(self.list.count())]
        blocker = QSignalBlocker(self.list)
        if known != ["", *names]:
            self.list.clear()
            self.list.addItem(YOU, "")
            for name in names:
                self.list.addItem(name, name)
        self.list.setCurrentIndex(max(self.list.findData(now), 0))
        blocker.unblock()
        self._say()
