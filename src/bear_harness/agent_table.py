"""The list of agents and the figures above it."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPoint, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QHeaderView,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from .theme import C, S, changed, label
from .ui import clean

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

    def cells(self) -> tuple[str, ...]:
        state = f"{STATES[self.kind][0]} {self.state}"
        return self.name, self.site, state, self.send, self.cost, self.task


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


class AgentTable(QTableWidget):
    """One row for each agent. The chosen one is in the Assistant panel."""

    chosen = Signal(object)  # the key of a row
    opened = Signal(object)  # by a double click or Enter
    menu_wanted = Signal(object, QPoint)

    def __init__(self) -> None:
        super().__init__(0, len(COLUMNS))
        self.rows: list[Row] = []
        self.current: object = None
        self.setObjectName("agentTable")
        self.setAccessibleName("Agents")
        self.setHorizontalHeaderLabels(list(COLUMNS))
        self.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setTabKeyNavigation(False)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._headers()
        self.itemSelectionChanged.connect(self._selected)
        self.cellDoubleClicked.connect(lambda *_: self._open())
        self.customContextMenuRequested.connect(self._menu)
        changed(QApplication.instance()).connect(self._refill)

    def _headers(self) -> None:
        self.verticalHeader().hide()
        self.verticalHeader().setMinimumSectionSize(S["list-row"])
        self.verticalHeader().setDefaultSectionSize(S["queue-row"])
        header = self.horizontalHeader()
        header.setFixedHeight(S["table-header"])
        header.setHighlightSections(False)
        header.setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        header.setStretchLastSection(True)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for index, width in enumerate(COLUMNS.values()):
            if width:
                self.setColumnWidth(index, width)
        header.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(True)
        header.sortIndicatorChanged.connect(self._refill)

    def _refill(self, *_) -> None:
        self.fill(self.rows)

    def fill(self, rows: list[Row]) -> None:
        """Show these agents. The chosen row stays chosen."""
        self.rows = self._sorted(rows)
        blocker = QSignalBlocker(self)
        self.setRowCount(len(self.rows))
        for line, one in enumerate(self.rows):
            for column, text in enumerate(one.cells()):
                self._put(line, column, clean(text))
            tone = QColor(C[STATES[one.kind][1]])
            self.item(line, list(COLUMNS).index("State")).setForeground(tone)
        self._mark_current()
        blocker.unblock()

    def _put(self, line: int, column: int, text: str) -> None:
        item = self.item(line, column)
        if item is None:
            item = QTableWidgetItem()
            self.setItem(line, column, item)
        if item.text() != text:
            item.setText(text)
            item.setToolTip(text)

    def _sorted(self, rows: list[Row]) -> list[Row]:
        header = self.horizontalHeader()
        column = header.sortIndicatorSection()
        if not 0 <= column < len(COLUMNS):
            return list(rows)
        down = header.sortIndicatorOrder() == Qt.SortOrder.DescendingOrder
        return sorted(
            rows, key=lambda r: r.cells()[column].casefold(), reverse=down
        )

    def choose(self, key: object) -> None:
        """Mark the agent in front, without saying that it was chosen."""
        self.current = key
        blocker = QSignalBlocker(self)
        self._mark_current()
        blocker.unblock()

    def _mark_current(self) -> None:
        lines = [n for n, r in enumerate(self.rows) if r.key is self.current]
        if lines:
            self.selectRow(lines[0])
        else:
            self.clearSelection()

    def key_at(self, line: int) -> object:
        return self.rows[line].key if 0 <= line < len(self.rows) else None

    def _selected(self) -> None:
        if lines := self.selectionModel().selectedRows():
            self.chosen.emit(self.key_at(lines[0].row()))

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
