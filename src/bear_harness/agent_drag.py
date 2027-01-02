"""Drag an agent in the list onto the one that should lead it."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QMimeData, QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QPainter, QPen
from PySide6.QtWidgets import QAbstractItemView, QLabel

from .plain_table import PlainTable
from .theme import C, S

KIND = "application/x-bear-harness-agent"
OUT = -1  # the room below the rows, which stands for the user


class DragTable(PlainTable):
    """Rows with a ``name`` that can be dropped on each other.

    A press chooses a row only once the button is up again, as the start of a
    drag should not open an agent. While a drag goes on, the rows stay as they
    are.
    """

    moved = Signal(str, str)  # an agent, and its new lead or "" for the user
    hinted = Signal(str, bool)  # what a drop here does, and whether it can be
    dragging = Signal(str)  # the agent, or "" once it is over

    def __init__(self, name: str, columns: dict[str, int]) -> None:
        super().__init__(name, columns)
        self.dragged = ""
        self.pressed = False
        self.later: list | None = None  # rows that came during the drag
        self.target: tuple[int, bool] | None = None  # a line, and if it may
        # Set by the window: whether an agent can go there, and words for it.
        self.verdict: Callable[[str, str], tuple[bool, str]] = (
            lambda _name, _lead: (False, "")
        )
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDropIndicatorShown(False)

    def fill(self, rows: list) -> None:
        if self.dragged or self.pressed:
            self.later = rows
        else:
            super().fill(rows)

    def _selected(self) -> None:
        if not self.pressed:
            super()._selected()

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            event.accept()  # the menu of an agent does not open its page
            return
        self.pressed = event.button() == Qt.MouseButton.LeftButton
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        if self.pressed:
            self.pressed = False
            key = self.key_at(self.currentRow())
            self._catch_up()
            if key is not None and not self.is_current(key):
                self.chosen.emit(key)

    def _catch_up(self) -> None:
        rows, self.later = self.later, None
        if rows is not None:
            self.fill(rows)

    # --- the drag -------------------------------------------------------------

    def startDrag(self, _actions) -> None:
        line = self.currentRow()
        if not 0 <= line < len(self.rows):
            return
        self.dragged = self.rows[line].name
        drag = QDrag(self)
        data = QMimeData()
        data.setData(KIND, self.dragged.encode())
        drag.setMimeData(data)
        drag.setPixmap(self.viewport().grab(self._rect(line)))
        drag.setHotSpot(QPoint(S["gap"], S["gap"]))
        self.dragging.emit(self.dragged)
        try:
            drag.exec(Qt.DropAction.MoveAction)
        finally:
            self.end_drag()

    def end_drag(self) -> None:
        self.dragged, self.pressed = "", False
        self.point_at(None)
        self.dragging.emit("")
        self._catch_up()
        self.choose(self.current)  # the press had marked another row

    def point_at(self, line: int | None) -> bool:
        """Show what a drop there does. Returns whether it can be done."""
        allowed, words = False, ""
        if line is not None:
            lead = "" if line == OUT else self.rows[line].name
            allowed, words = self.verdict(self.dragged, lead)
        target = None if line is None else (line, allowed)
        if target != self.target:
            self.target = target
            self.viewport().update()
            self.hinted.emit(words, allowed)
        return allowed

    def drop_at(self, line: int) -> None:
        name, lead = self.dragged, "" if line == OUT else self.rows[line].name
        if name and self.verdict(name, lead)[0]:
            self.moved.emit(name, lead)

    def _line(self, event) -> int:
        return self.rowAt(event.position().toPoint().y())  # OUT below them

    def _takes(self, event) -> bool:
        return bool(self.dragged) and event.mimeData().hasFormat(KIND)

    def dragEnterEvent(self, event) -> None:
        """A drag starts on its own row, where it cannot be dropped. Without
        a yes here, Qt would tell nothing of the rows after that."""
        event.setAccepted(self._takes(event))

    def dragMoveEvent(self, event) -> None:
        if not self._takes(event):
            event.ignore()
            return
        self._scroll(event.position().toPoint().y())
        if self.point_at(self._line(event)):
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
        else:
            event.ignore()

    def _scroll(self, y: int) -> None:
        """Bring more rows into view near an edge."""
        edge, bar = S["list-row"], self.verticalScrollBar()
        if y < edge:
            bar.setValue(bar.value() - 1)
        elif y > self.viewport().height() - edge:
            bar.setValue(bar.value() + 1)

    def dragLeaveEvent(self, event) -> None:
        self.point_at(None)
        event.accept()

    def dropEvent(self, event) -> None:
        """Only the window moves an agent, so the table moves nothing."""
        line = self._line(event) if self.dragged else OUT
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()
        self.drop_at(line)

    # --- how it looks ---------------------------------------------------------

    def _rect(self, line: int) -> QRect:
        room = self.viewport().rect()
        if line == OUT:
            return room
        top, height = self.rowViewportPosition(line), self.rowHeight(line)
        return QRect(0, top, room.width(), height)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self.target:
            return
        line, allowed = self.target
        painter = QPainter(self.viewport())
        width = S["focus-line"]
        painter.setPen(QPen(QColor(C["accent" if allowed else "fail"]), width))
        inset = width // 2 + 1
        painter.drawRect(
            self._rect(line).adjusted(inset, inset, -inset, -inset)
        )
        painter.end()


class DropOut(QLabel):
    """A place under the list to take an agent out from under its lead, as a
    long list leaves no room below its rows."""

    def __init__(self, table: DragTable) -> None:
        super().__init__("Drop here to let it report to you", objectName="out")
        self.table = table
        self.setAcceptDrops(True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedHeight(S["queue-row"])
        self.hide()
        table.dragging.connect(self._dragging)

    def _dragging(self, name: str) -> None:
        self.setVisible(bool(name) and self.table.verdict(name, "")[0])

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(KIND) and self.table.point_at(OUT):
            event.acceptProposedAction()

    def dragLeaveEvent(self, event) -> None:
        self.table.point_at(None)
        event.accept()

    def dropEvent(self, event) -> None:
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()
        self.table.drop_at(OUT)
