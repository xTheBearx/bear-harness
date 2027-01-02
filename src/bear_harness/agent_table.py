"""The list of agents and the figures above it."""

from __future__ import annotations

from dataclasses import dataclass, replace

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QPushButton, QVBoxLayout

from .agent_drag import DragTable
from .theme import C, S, label

# A kind of state: its sign, its colour and the title of its card.
STATES = {
    "waits": ("⚠", "warn", "Needs you"),
    "busy": ("◐", "accent", "At work"),
    "idle": ("✓", "pass", "Ready"),
    "off": ("·", "muted", "Not open"),
}
COLUMNS = {
    "Agent": 100,
    "Runs on": 105,
    "State": 160,
    "Send by": 88,
    "Cost today": 90,
    "Task": 0,
}


@dataclass(frozen=True)
class Row:
    """One agent: its page, or what was saved of it if it is not open."""

    key: object
    kind: str  # a key of STATES
    name: str
    site: str
    state: str
    send: str
    cost: str
    task: str
    depth: int = 0  # how many leads are above it

    def cells(self) -> tuple[str, ...]:
        state = f"{STATES[self.kind][0]} {self.state}"
        name = f"{'    ' * (self.depth - 1)}└ {self.name}"
        name = name if self.depth else self.name
        return name, self.site, state, self.send, self.cost, self.task


class Card(QPushButton):
    """A figure over the table. Pressing it shows only what it counts."""

    def __init__(self, kind: str) -> None:
        super().__init__(objectName="figureCard")
        self.kind = kind
        self.title = STATES[kind][2]
        self.setProperty("tone", kind)
        self.setCheckable(True)
        self.setFixedHeight(S["card-height"])
        self.setMinimumWidth(S["card-min"] - S["rail"])
        self.figure = label("0")
        self.figure.setObjectName("figure")
        column = QVBoxLayout(self)
        column.setContentsMargins(S["gap-group"], S["gap"], S["gap"], S["gap"])
        column.setSpacing(0)
        for part in (label(self.title, dim=True), self.figure):
            part.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            column.addWidget(part)

    def count(self, number: int) -> None:
        self.figure.setText(str(number))
        self.setAccessibleName(f"{self.title}: {number}")
        self.setToolTip(
            "Show all agents"
            if self.isChecked()
            else f"Show only these: {self.title.lower()}"
        )


class AgentTable(DragTable):
    """One row for each agent. The chosen one is in the Assistant panel. Drag
    one onto another to put it under that one."""

    opened = Signal(object)  # by a double click or Enter
    menu_wanted = Signal(object, QPoint)

    def __init__(self) -> None:
        super().__init__("Agents", COLUMNS)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header = self.horizontalHeader()
        header.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(True)
        header.sortIndicatorChanged.connect(self._refill)
        self.cellDoubleClicked.connect(lambda *_: self._open())
        self.customContextMenuRequested.connect(self._menu)

    def fill(self, rows: list[Row]) -> None:
        super().fill(self._sorted(rows))

    def paint_row(self, line: int, one: Row) -> None:
        tone = QColor(C[STATES[one.kind][1]])
        self.cell(line, "State").setForeground(tone)

    def _sorted(self, rows: list[Row]) -> list[Row]:
        header = self.horizontalHeader()
        column = header.sortIndicatorSection()
        if not 0 <= column < len(COLUMNS):
            return list(rows)
        # In another order, an agent does not stand under its lead.
        rows = [replace(r, depth=0) for r in rows]
        down = header.sortIndicatorOrder() == Qt.SortOrder.DescendingOrder
        return sorted(
            rows, key=lambda r: r.cells()[column].casefold(), reverse=down
        )

    def _open(self) -> None:
        if key := self.key_at(self.currentRow()):
            self.opened.emit(key)

    def _menu(self, place: QPoint) -> None:
        if key := self.key_at(self.rowAt(place.y())):
            self.menu_wanted.emit(key, self.viewport().mapToGlobal(place))

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._open()
        else:
            super().keyPressEvent(event)
