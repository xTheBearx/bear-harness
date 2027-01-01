"""A table of text with a fixed look, for the lists of agents and messages."""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QHeaderView,
    QTableWidget,
    QTableWidgetItem,
)

from .theme import S, changed
from .ui import clean


class PlainTable(QTableWidget):
    """Each row is an object with ``key`` and ``cells()``."""

    chosen = Signal(object)  # the key of a row

    def __init__(self, name: str, columns: dict[str, int]) -> None:
        super().__init__(0, len(columns))
        self.columns = columns  # title -> width, 0 for the rest of the room
        self.rows: list = []
        self.current: object = None
        self.setObjectName("plainTable")
        self.setAccessibleName(name)
        self.setHorizontalHeaderLabels(list(columns))
        self.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setTabKeyNavigation(False)
        self._headers()
        self.itemSelectionChanged.connect(self._selected)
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
        last = list(self.columns)[-1]
        header.setStretchLastSection(not self.columns[last])
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for index, width in enumerate(self.columns.values()):
            if width:
                self.setColumnWidth(index, width)
            elif index < len(self.columns) - 1:
                header.setSectionResizeMode(
                    index, QHeaderView.ResizeMode.Stretch
                )

    def _refill(self, *_) -> None:
        self.fill(self.rows)

    def fill(self, rows: list) -> None:
        """Show these rows. The chosen one stays chosen."""
        self.rows = rows
        blocker = QSignalBlocker(self)
        self.setRowCount(len(rows))
        for line, one in enumerate(rows):
            for column, text in enumerate(one.cells()):
                self._put(line, column, clean(text))
            self.paint_row(line, one)
        self._mark_current()
        blocker.unblock()

    def paint_row(self, line: int, one) -> None:
        """Give cells of a row their colour."""

    def cell(self, line: int, title: str) -> QTableWidgetItem:
        return self.item(line, list(self.columns).index(title))

    def _put(self, line: int, column: int, text: str) -> None:
        item = self.item(line, column)
        if item is None:
            item = QTableWidgetItem()
            self.setItem(line, column, item)
        if item.text() != text:
            item.setText(text)
            item.setToolTip(text)

    def choose(self, key: object) -> None:
        """Mark a row, without saying that it was chosen."""
        self.current = key
        blocker = QSignalBlocker(self)
        self._mark_current()
        blocker.unblock()

    def is_current(self, key: object) -> bool:
        return key is self.current

    def _mark_current(self) -> None:
        lines = [n for n, r in enumerate(self.rows) if self.is_current(r.key)]
        if lines:
            self.selectRow(lines[0])
        else:
            self.clearSelection()

    def key_at(self, line: int) -> object:
        return self.rows[line].key if 0 <= line < len(self.rows) else None

    def _selected(self) -> None:
        if lines := self.selectionModel().selectedRows():
            self.chosen.emit(self.key_at(lines[0].row()))
