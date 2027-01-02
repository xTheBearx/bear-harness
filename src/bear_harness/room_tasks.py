"""The task list of a lead, as the user sees and changes it."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QLineEdit, QVBoxLayout, QWidget

from .plain_table import PlainTable
from .task_desk import LONGEST_TASK
from .task_store import TASK_STATES, Task
from .theme import C, S, allow, button, label, row

COLUMNS = {"No.": 44, "Task": 0, "State": 90, "Agent": 100}
LOOKS = {
    "free": ("·", "muted"),
    "taken": ("◐", "accent"),
    "done": ("✓", "pass"),
}


@dataclass(frozen=True)
class Line:
    task: Task
    clashes: tuple[int, ...] = ()  # other tasks at work on the same files

    @property
    def key(self) -> int:
        return self.task.id

    def cells(self) -> tuple[str, ...]:
        t = self.task
        text = f"{t.text}  ·  {t.files}" if t.files else t.text
        text += f"  →  {t.result}" if t.result else ""
        if self.clashes:
            others = ", ".join(map(str, self.clashes))
            text += f"  ⚠ Same files as task {others}"
        state = f"{self.look[0]} {TASK_STATES[t.state]}"
        return str(t.id), text, state, t.agent

    @property
    def look(self) -> tuple[str, str]:
        """Its sign and colour."""
        return ("⚠", "warn") if self.clashes else LOOKS[self.task.state]


class TaskTable(PlainTable):
    def __init__(self) -> None:
        super().__init__("Tasks of this room", COLUMNS)

    def paint_row(self, line: int, one: Line) -> None:
        self.cell(line, "State").setForeground(QColor(C[one.look[1]]))
        self.cell(line, "No.").setForeground(QColor(C["muted"]))

    def is_current(self, key: object) -> bool:
        return key == self.current


class TasksPane(QWidget):
    """The list, a field for a new task, and what to do with a chosen one."""

    added = Signal(str)
    started = Signal()
    changed = Signal(int, str)  # a number and a state
    removed = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self.tasks: dict[int, Task] = {}
        self.table = TaskTable()
        self.table.chosen.connect(self._choose)
        self.none = label(
            "No task yet. The lead or you can add some.", dim=True
        )
        self.new = QLineEdit(placeholderText="New task")
        self.new.setAccessibleName("New task")
        self.new.setMaxLength(LONGEST_TASK)
        self.new.returnPressed.connect(self._add)
        self.new.textChanged.connect(lambda _text: self._show_buttons())
        self._make_buttons()
        lines = QVBoxLayout(self)
        lines.setContentsMargins(0, 0, 0, 0)
        lines.setSpacing(S["gap"])
        lines.addWidget(self.table, 1)
        lines.addWidget(self.none)
        first = row(self.new, self.add, self.start)
        first.setStretch(0, 1)
        lines.addLayout(first)
        lines.addLayout(row(self.free, self.done, self.remove, None))
        self._show_buttons()

    def _make_buttons(self) -> None:
        self.add = button("Add", self._add)
        self.start = button("Start work", self.started.emit)
        self.start.setToolTip(
            "Write to the agents of this room that they take the free tasks"
        )
        self.free = button("Set free", lambda: self._change("free"))
        self.free.setToolTip("Nobody has it, and it is not done")
        self.done = button("Done", lambda: self._change("done"))
        self.remove = button("Remove", lambda: self.removed.emit(self.current))

    @property
    def current(self) -> int:
        number = self.table.current
        return number if number in self.tasks else 0

    def show_tasks(
        self, tasks: list[Task], clashes: dict[int, list[int]]
    ) -> None:
        """What is not done comes first. ``clashes`` has the other tasks with
        the same files."""
        self.tasks = {t.id: t for t in tasks}
        left = sorted(tasks, key=lambda t: (t.state == "done", t.id))
        lines = [Line(t, tuple(clashes.get(t.id, ()))) for t in left]
        self.table.fill(lines)
        self.none.setVisible(not tasks)
        self._show_buttons()

    def _show_buttons(self) -> None:
        task = self.tasks.get(self.current)
        allow(self.add, bool(self.new.text().strip()), "Write the task first.")
        allow(
            self.start,
            any(t.state == "free" for t in self.tasks.values()),
            "No task is free.",
        )
        for control, state, already in (
            (self.free, "free", "It is free already."),
            (self.done, "done", "It is done already."),
            (self.remove, "", ""),
        ):
            able = bool(task and task.state != state)
            allow(control, able, already if task else "Choose a task first.")

    def _choose(self, number: int) -> None:
        self.table.current = number
        self._show_buttons()

    def _change(self, state: str) -> None:
        self.changed.emit(self.current, state)

    def _add(self) -> None:
        if text := self.new.text().strip():
            self.added.emit(text)
            self.new.clear()
