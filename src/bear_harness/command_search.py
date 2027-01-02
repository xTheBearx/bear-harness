"""Finds a command of the menus by its name."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QEvent, QKeyCombination, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QKeyEvent, QPalette
from PySide6.QtWidgets import QLineEdit, QMenu, QMenuBar, QStyledItemDelegate

from .frames import Framed
from .plain_table import PlainTable
from .theme import C, S, label

MOVES = {
    Qt.Key.Key_Up: -1,
    Qt.Key.Key_Down: 1,
    Qt.Key.Key_PageUp: -10,
    Qt.Key.Key_PageDown: 10,
}


def plain(text: str) -> str:
    """The words of a menu, without the marks for its Alt key."""
    return text.replace("&&", "\0").replace("&", "").replace("\0", "&")


@dataclass(frozen=True)
class Command:
    """One command, as the menus show it."""

    key: QAction
    menus: tuple[QMenu, ...]  # from the menu bar down to it

    @property
    def name(self) -> str:
        return plain(self.key.text())

    @property
    def place(self) -> str:
        return " › ".join(plain(menu.title()) for menu in self.menus)

    def usable(self) -> bool:
        return not self._greyed()

    def reason(self) -> str:
        """Why it is grey, if anything says so."""
        greyed = self._greyed()
        if not greyed:
            return ""
        tip = greyed[0].toolTip()
        # Without a reason, Qt answers with the title.
        return "" if tip == plain(greyed[0].text()).rstrip("…") else tip

    def _greyed(self) -> list[QAction]:
        steps = (*(menu.menuAction() for menu in self.menus), self.key)
        return [step for step in steps if not step.isEnabled()]

    def cells(self) -> tuple[str, ...]:
        on = "✓ " if self.key.isChecked() else ""
        keys = self.key.shortcut().toString(
            self.key.shortcut().SequenceFormat.NativeText
        )
        return on + self.name, self.place, keys

    def rank(self, words: list[str]) -> int | None:
        """How well it fits: less is better, and None is not at all."""
        name = self.name.casefold()
        whole = f"{self.place} {name}".casefold()
        if not all(word in whole for word in words):
            return None
        if name.startswith(" ".join(words)):
            return 0
        return 1 if all(word in name for word in words) else 2


def commands_of(bar: QMenuBar) -> list[Command]:
    """Every command in the menus, once, in their order."""
    found: dict[QAction, Command] = {}

    def look(menu: QMenu, above: tuple[QMenu, ...]) -> None:
        menu.aboutToShow.emit()  # fills it, and greys what cannot be used
        path = (*above, menu)
        for action in menu.actions():
            if action.menu():
                look(action.menu(), path)
            elif action.isVisible() and not action.isSeparator():
                found.setdefault(action, Command(action, path))

    for action in bar.actions():
        if action.isVisible() and action.menu():
            look(action.menu(), ())
    return list(found.values())


class Greyed(QStyledItemDelegate):
    """A command that cannot be used looks so when it is chosen, too."""

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        if not self.parent().rows[index.row()].usable():
            option.palette.setColor(
                QPalette.ColorRole.HighlightedText, QColor(C["muted"])
            )


class CommandTable(PlainTable):
    """What was found, with its menu and its key."""

    def __init__(self) -> None:
        columns = {
            "Command": 0,
            "Menu": S["side-panel"] // 2,
            "Key": S["card-min"],
        }
        super().__init__("Commands", columns)
        self.horizontalHeader().hide()
        self.setItemDelegate(Greyed(self))

    def paint_row(self, line: int, one: Command) -> None:
        usable = one.usable()
        for title in self.columns:
            first = title == "Command"
            color = ("text" if first else "muted") if usable else "disabled"
            cell = self.cell(line, title)
            cell.setForeground(QColor(C[color]))
            cell.setToolTip(one.reason())
        self.cell(line, "Key").setTextAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )


class CommandSearch(Framed):
    """It has no buttons: Enter runs the chosen command, Esc closes it."""

    def __init__(self, parent, commands: list[Command]) -> None:
        super().__init__(parent, "Search commands")
        self.commands = commands
        self.field = QLineEdit(placeholderText="Search commands")
        self.field.setAccessibleName("Search commands")
        self.table = CommandTable()
        self.note = label("", dim=True)  # it keeps its room when it is empty
        lines = self.lines()
        for part in (self.field, self.table, self.note):
            lines.addWidget(part)
        for part in (self.field, self.table):
            part.installEventFilter(self)
        self.field.textChanged.connect(self.search)
        self.table.chosen.connect(self._explain)
        self.table.clicked.connect(lambda _place: self.run())
        for command in commands:
            command.key.changed.connect(self._changed)
        self._stale = False
        self.resize(S["overlay-min"], S["side-panel"] * 4 // 3)
        self.search()

    def search(self, text: str = "") -> None:
        words = text.casefold().split()
        ranked = [(one.rank(words), one) for one in self.commands]
        rows = [pair for pair in ranked if pair[0] is not None]
        rows.sort(key=lambda pair: pair[0])  # equals keep their order
        found = [one for _, one in rows]
        usable = (one.key for one in found if one.usable())
        first = next(usable, found[0].key if found else None)
        self.table.current = first
        self.table.fill(found)
        self._explain(first)

    def _changed(self) -> None:
        if not self._stale:  # many change together
            self._stale = True
            QTimer.singleShot(0, self, self._renew)

    def _renew(self) -> None:
        self._stale = False
        self.table.fill(self.table.rows)
        self._explain(self.table.current)

    def _explain(self, key: QAction | None) -> None:
        """Say why the chosen one is grey, as the keyboard has no tooltip."""
        self.table.current = key
        chosen = self._chosen()
        text = chosen.reason() if chosen else "No command has these words."
        self.note.setText(text)
        self.field.setAccessibleDescription(
            ", ".join(filter(None, (chosen and chosen.name, text)))
        )

    def _chosen(self) -> Command | None:
        rows = self.table.rows
        return next((r for r in rows if r.key is self.table.current), None)

    def eventFilter(self, part, event) -> bool:
        if event.type() != QEvent.Type.KeyPress:
            return False
        return self._key(part, event)

    def _key(self, part, event: QKeyEvent) -> bool:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.run()
            return True
        if part is self.field and event.key() in MOVES:
            self.move_by(MOVES[event.key()])
            return True
        if part is self.table and event.text().strip() and _bare(event):
            self.field.setFocus()  # typing goes on with the search
            self.field.insert(event.text())
            return True
        return False

    def move_by(self, lines: int) -> None:
        last = self.table.rowCount() - 1
        if last >= 0:
            line = self.table.currentRow() + lines
            self.table.selectRow(max(0, min(line, last)))

    def run(self) -> None:
        chosen = self._chosen()
        if chosen and chosen.usable():
            self.accept()
            # After this window, so that the keyboard is back in its place.
            QTimer.singleShot(0, chosen.key, chosen.key.trigger)


def _bare(event: QKeyEvent) -> bool:
    combined: QKeyCombination = event.keyCombination()
    return combined.keyboardModifiers() in (
        Qt.KeyboardModifier.NoModifier,
        Qt.KeyboardModifier.ShiftModifier,
    )
