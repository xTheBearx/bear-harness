"""The files that changed in a copy, each with a box to tick."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor

from .copy_merge import CLASH, MERGED, ODD, READY, Answer, Item
from .plain_table import PlainTable
from .theme import C

COLUMNS = {"File": 0, "Change": 78, "State": 92}
# What the state is called, and what it means.
STATES = {
    READY: ("✓ Ready", "Nothing in the project is in its way"),
    MERGED: ("✓ Merged", "The project changed other lines. Both are kept"),
    CLASH: ("⚠ Decide", "The same lines changed in the project"),
    ODD: ("✕ By hand", "A link, or a repository inside the project"),
}
SETTLED = {
    "ours": "The project's file stays as it is",
    "theirs": "The copy's file is taken as it is",
    "delete": "The file is deleted",
    "text": "The result that you kept is taken",
}


@dataclass(frozen=True)
class FileRow:
    key: Item
    answer: Answer | None

    def cells(self) -> tuple[str, ...]:
        return self.key.name, self.key.what, self.state()[0]

    def state(self) -> tuple[str, str]:
        if self.answer:
            return "✓ Decided", SETTLED[self.answer.choice]
        return STATES[self.key.state]

    @property
    def can_go(self) -> bool:
        return self.key.can_go or bool(self.answer)


class FileTable(PlainTable):
    """What is ticked goes into the project."""

    ticked = Signal()

    def __init__(self) -> None:
        self.left_out: set[str] = set()  # files that the user unticked
        super().__init__("Files that changed in the copy", COLUMNS)
        self.itemChanged.connect(self._changed)

    def paint_row(self, line: int, one: FileRow) -> None:
        box = self.item(line, 0)
        flags = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
        box.setFlags(
            flags | Qt.ItemFlag.ItemIsUserCheckable if one.can_go else flags
        )
        on = one.can_go and one.key.name not in self.left_out
        states = Qt.CheckState
        box.setCheckState(states.Checked if on else states.Unchecked)
        words, meaning = one.state()
        tone = {"✓": "pass", "⚠": "warn", "✕": "fail"}[words[0]]
        state = self.cell(line, "State")
        state.setForeground(QColor(C[tone]))
        state.setToolTip(meaning)

    def _changed(self, item) -> None:
        if item.column():
            return
        name = self.rows[item.row()].key.name
        if item.checkState() == Qt.CheckState.Checked:
            self.left_out.discard(name)
        elif self.rows[item.row()].can_go:
            self.left_out.add(name)
        self.ticked.emit()

    def chosen_items(self) -> list[Item]:
        return [
            r.key
            for r in self.rows
            if r.can_go and r.key.name not in self.left_out
        ]
