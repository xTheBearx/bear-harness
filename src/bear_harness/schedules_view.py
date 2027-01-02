"""The schedules of the open project, as the user sees and changes them."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QVBoxLayout, QWidget

from .mail_store import Message
from .plain_table import PlainTable
from .schedule_store import Schedule
from .schedule_times import moment
from .theme import C, S, allow, button, label, row, wrapped

COLUMNS = {"Agent": 90, "Request": 0, "When": 140, "Next": 115, "Last": 160}
NONE = (
    "No schedule yet. One sends a request of yours to an agent at the times "
    "you set, while Bear Harness is open with this project."
)
# What came of the last request: the words, the tone and a sentence.
CAME = {
    "waits": ("· Waits for its turn", "muted", ""),
    "held": ("⚠ Held back", "warn", "You stopped this agent before."),
    "going": ("◐ On its way", "accent", ""),
    "page": ("⚠ Press send", "warn", "You press send there, on its page."),
    "sent": ("◐ At work", "accent", ""),
    "answered": ("✓ Done", "pass", ""),
    "read": ("✓ Done", "pass", ""),
    "failed": ("✕ Failed", "fail", ""),
    "unknown": ("⚠ Not known if it arrived", "warn", ""),
    "withdrawn": ("· Withdrawn", "muted", ""),
}


@dataclass(frozen=True)
class Line:
    """A schedule with the message of its last time."""

    schedule: Schedule
    last: Message | None
    hindered: str  # why it cannot go out now
    now: float

    @property
    def key(self) -> int:
        return self.schedule.id

    def came(self) -> tuple[str, str, str]:
        one, last = self.schedule, self.last
        if one.note:
            return f"⚠ {one.note}", "warn", one.why
        if not last:
            return "", "muted", ""
        words, tone, why = CAME[last.state]
        return f"{moment(last.at, self.now)}  {words}", tone, last.why or why

    def cells(self) -> tuple[str, ...]:
        one = self.schedule
        due = moment(one.next, self.now) if one.next else "Over"
        text = " ".join(one.text.split())
        due = due if one.on or not one.next else "Paused"
        return one.agent, text, one.timing.words(), due, self.came()[0]


class ScheduleTable(PlainTable):
    opened = Signal()

    def __init__(self) -> None:
        super().__init__("Schedules", COLUMNS)
        self.doubleClicked.connect(lambda _place: self.opened.emit())

    def paint_row(self, line: int, one: Line) -> None:
        _, tone, why = one.came()
        last = self.cell(line, "Last")
        last.setForeground(QColor(C[tone]))
        last.setToolTip(why or last.text())
        for title in ("Agent", "Request", "When", "Next"):
            color = "text" if one.schedule.on else "muted"
            self.cell(line, title).setForeground(QColor(C[color]))

    def is_current(self, key: object) -> bool:
        return key == self.current

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.opened.emit()
        else:
            super().keyPressEvent(event)


class SchedulesPane(QWidget):
    """The list, and what to do with the chosen one."""

    wanted = Signal()  # a new schedule
    opened = Signal(int)  # one to change
    switched = Signal(int, bool)
    sent = Signal(int)
    removed = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self.lines: dict[int, Line] = {}
        self.words = ""
        self.table = ScheduleTable()
        self.table.chosen.connect(self._choose)
        self.table.opened.connect(lambda: self.opened.emit(self.current))
        self.none = wrapped(NONE)
        self.none.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.why = label("", dim=True)
        self._make_buttons()
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(S["gap"])
        column.addWidget(self.table, 1)
        column.addWidget(self.none)
        column.addWidget(self.why)
        column.addLayout(row(self.new, *self.about_one, None))
        self.show_lines([])

    def _make_buttons(self) -> None:
        self.new = button("New schedule…", self.wanted.emit)
        self.change = button("Change…", lambda: self.opened.emit(self.current))
        self.pause = button("Pause", self._switch)
        self.now = button("Send now", lambda: self.sent.emit(self.current))
        self.now.setToolTip("Send the request once more, besides its times")
        self.remove = button("Remove", lambda: self.removed.emit(self.current))
        self.about_one = (self.change, self.pause, self.now, self.remove)

    @property
    def current(self) -> int:
        number = self.table.current
        return number if number in self.lines else 0

    def show_lines(self, lines: list[Line]) -> None:
        self.lines = {line.key: line for line in lines}
        self._show()

    def filter(self, words: str) -> None:
        self.words = words
        self._show()

    def _show(self) -> None:
        words = self.words.casefold().split()
        shown = [
            line
            for line in self.lines.values()
            if all(w in " ".join(line.cells()).casefold() for w in words)
        ]
        shown.sort(key=self._order)
        self.table.fill(shown)
        self.none.setVisible(not self.lines)
        self._show_buttons()

    @staticmethod
    def _order(line: Line) -> tuple:
        one = line.schedule
        return not one.on, one.next or 0, one.id

    def _show_buttons(self) -> None:
        line = self.lines.get(self.current)
        choose = "Choose a schedule first."
        for control in (self.change, self.remove):
            allow(control, bool(line), choose)
        on = bool(line and line.schedule.on)
        over = bool(line and line.schedule.next is None)
        self.pause.setText("Pause" if on or not line else "Go on")
        why = "Its time is over. Change it to set a new one."
        allow(self.pause, bool(line) and not over, why if line else choose)
        hindered = line.hindered if line else choose
        allow(self.now, not hindered, hindered)
        self.why.setText(line.came()[2] if line else "")

    def _choose(self, number: int) -> None:
        self.table.current = number
        self._show_buttons()

    def _switch(self) -> None:
        line = self.lines[self.current]
        self.switched.emit(line.key, not line.schedule.on)
