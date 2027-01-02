"""Decisions as the user sees them: in a conversation and in the list."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QFrame, QPlainTextEdit, QVBoxLayout, QWidget

from .approvals import KINDS
from .conversation import TextBlock
from .mail_store import Decision
from .message_card import clock
from .plain_table import PlainTable
from .theme import (
    C,
    S,
    button,
    elided,
    label,
    panel,
    refresh_state,
    row,
    wrapped,
)
from .ui import clean

COLUMNS = {
    "Time": 84,
    "Agent": 90,
    "Asked for": 190,
    "Decided by": 110,
    "Reason": 0,
}


def asked(d: Decision) -> str:
    """What it was about, in one line."""
    title = " ".join(d.title.split()).rstrip("?")
    detail = d.detail.partition("\n")[2].strip().partition("\n")[0]
    edit = d.kind == "edit" or detail.startswith("---")
    return title if edit or not detail else f"{title}: {detail}"


def verdict(d: Decision) -> str:
    return f"{'✓' if d.allowed else '✕'} {d.decider or 'You'}"


class DecisionCard(QFrame):
    """What a lead decided, in the conversation of the agent that asked."""

    taken_back = Signal(str)  # the name of the lead

    def __init__(self, d: Decision) -> None:
        super().__init__(objectName="message")
        mark = label("✓" if d.allowed else "✕")
        refresh_state(mark, "pass" if d.allowed else "fail")
        mark.setAlignment(Qt.AlignmentFlag.AlignTop)
        what = "allowed" if d.allowed else "declined"
        head = TextBlock(f"{d.decider} {what} this: {asked(d)}")
        back = button(
            "Take authority back", lambda: self.taken_back.emit(d.decider)
        )
        back.setToolTip(
            f"{d.decider} decides nothing any more. Requests come to you."
        )
        column = QVBoxLayout(self)
        column.setContentsMargins(*([S["gap"]] * 4))
        column.setSpacing(S["gap"])
        line = row(mark, head)
        line.setStretch(1, 1)
        column.addLayout(line)
        column.addWidget(wrapped(clean(d.reason)))
        column.addLayout(row(back, None))


@dataclass(frozen=True)
class Line:
    decision: Decision
    key: int

    def cells(self) -> tuple[str, ...]:
        d = self.decision
        reason = " ".join(d.reason.split())
        return clock(d.at), d.asker, asked(d), verdict(d), reason


class DecisionTable(PlainTable):
    def __init__(self) -> None:
        super().__init__("Decisions", COLUMNS)

    def paint_row(self, line: int, one: Line) -> None:
        tone = "pass" if one.decision.allowed else "fail"
        self.cell(line, "Decided by").setForeground(QColor(C[tone]))
        self.cell(line, "Time").setForeground(QColor(C["muted"]))

    def is_current(self, key: object) -> bool:
        return key == self.current


class DecisionsPane(QWidget):
    """Everything that was allowed or declined, and what exactly it was."""

    taken_back = Signal(str)  # the name of a lead

    def __init__(self) -> None:
        super().__init__()
        self.decisions: list[Decision] = []
        self.leads: set[str] = set()  # that may decide something now
        self.words: list[str] = []
        self.table = DecisionTable()
        self.table.chosen.connect(self._chosen)
        self.none = label("", dim=True)
        self.none.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.head, self.why = elided(), elided(dim=True)
        self.head.setProperty("strong", True)
        self.text = QPlainTextEdit(objectName="detail")
        self.text.setReadOnly(True)
        self.text.setAccessibleName("What was asked for")
        self.text.setTabChangesFocus(True)
        self.back = button("Take authority back", self._take_back)
        self._lay_out()
        self._show()

    def _lay_out(self) -> None:
        inner = QVBoxLayout()
        inner.setContentsMargins(*([S["gap"]] * 4))
        inner.setSpacing(S["gap"])
        inner.addWidget(self.head)
        inner.addWidget(self.text)
        foot = row(self.why, self.back)
        foot.setStretch(0, 1)
        inner.addLayout(foot)
        self.detail = panel("changes", inner)
        self.detail.setFixedHeight(S["side-panel"] // 2)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(S["gap"])
        column.addWidget(self.table, 1)
        column.addWidget(self.none)
        column.addWidget(self.detail)

    def show_decisions(self, decisions: list[Decision]) -> None:
        self.decisions = decisions
        self._show()

    def show_leads(self, leads: set[str]) -> None:
        if leads != self.leads:
            self.leads = leads
            self._show_detail()

    def filter(self, text: str) -> None:
        self.words = text.casefold().split()
        self._show()

    def _show(self) -> None:
        lines = [Line(d, n) for n, d in enumerate(self.decisions)]
        shown = [
            line
            for line in reversed(lines)
            if all(
                w in " ".join([*line.cells(), line.decision.detail]).casefold()
                for w in self.words
            )
        ]
        self.table.fill(shown)
        self.none.setVisible(not shown)
        self.none.setText(
            "No decision fits. Clear the filter to see all."
            if self.decisions
            else "Nothing was decided yet."
        )
        self._show_detail()

    def _chosen(self, number: int) -> None:
        self.table.current = number
        self._show_detail()

    @property
    def current(self) -> Decision | None:
        number = self.table.current
        known = isinstance(number, int) and number < len(self.decisions)
        return self.decisions[number] if known else None

    def _show_detail(self) -> None:
        d = self.current
        self.detail.setVisible(bool(d))
        if not d:
            return
        what = "allowed" if d.allowed else "declined"
        kind = KINDS.get(d.kind, "")
        self.head.setText(f"{d.decider or 'You'} {what} this for {d.asker}")
        self.why.setText(
            f"{kind}. {d.reason}" if kind and d.kind != "user" else d.reason
        )
        if self.text.toPlainText() != clean(d.detail):
            self.text.setPlainText(clean(d.detail))
        self.back.setVisible(d.decider in self.leads)

    def _take_back(self) -> None:
        if self.current:
            self.taken_back.emit(self.current.decider)
