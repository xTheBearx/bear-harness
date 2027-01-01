"""The list of messages between agents, with the delivery of each."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QPlainTextEdit, QVBoxLayout, QWidget

from .mail_store import Message
from .message_card import SIGNS, clock, reason, receipt
from .plain_table import PlainTable
from .rules import KEPT_DAYS
from .theme import C, S, button, elided, label, panel, refresh_state, row
from .ui import clean

COLUMNS = {"Time": 84, "From": 90, "To": 90, "Message": 0, "Delivery": 170}
TONES = {"busy": "muted"}  # where a tone is not the name of a colour
AGAIN = {"held": "Deliver", "failed": "Send again", "unknown": "Send again"}
BACK = ("waits", "held", "failed", "unknown")


@dataclass(frozen=True)
class Line:
    message: Message

    @property
    def key(self) -> int:
        return self.message.id

    def cells(self) -> tuple[str, ...]:
        m = self.message
        text = " ".join(m.text.split())[:300]
        who = m.sender or "Bear Harness"
        return clock(m.at), who, m.receiver, text, receipt(m)


class MessageTable(PlainTable):
    def __init__(self) -> None:
        super().__init__("Messages between agents", COLUMNS)

    def paint_row(self, line: int, one: Line) -> None:
        tone = SIGNS[one.message.state][1]
        color = QColor(C[TONES.get(tone, tone)])
        self.cell(line, "Delivery").setForeground(color)
        self.cell(line, "Time").setForeground(QColor(C["muted"]))

    def is_current(self, key: object) -> bool:
        return key == self.current


class MessagesPane(QWidget):
    """The table, and the chosen message in full."""

    let_go = Signal(object)  # the numbers of messages
    withdrawn = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.mail: dict[int, Message] = {}
        self.words: list[str] = []
        self.table = MessageTable()
        self.table.chosen.connect(self._chosen)
        self.none = label("", dim=True)
        self.none.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.head, self.state, self.why = elided(), label(""), elided(dim=True)
        self.head.setProperty("strong", True)
        self.text = QPlainTextEdit(objectName="detail")
        self.text.setReadOnly(True)
        self.text.setAccessibleName("The whole message")
        self.text.setTabChangesFocus(True)
        self.again = button("", lambda: self.let_go.emit([self.current]))
        self.back = button(
            "Withdraw", lambda: self.withdrawn.emit([self.current])
        )
        self.back.setToolTip("The agent does not get this message")
        self.kept = label("", dim=True)
        self._lay_out()
        self.show_saving(True)
        self._show()

    @property
    def current(self) -> int:
        return self.table.current or 0

    def _lay_out(self) -> None:
        inner = QVBoxLayout()
        inner.setContentsMargins(*([S["gap"]] * 4))
        inner.setSpacing(S["gap"])
        head = row(self.head, self.state)
        head.setStretch(0, 1)
        inner.addLayout(head)
        inner.addWidget(self.text)
        foot = row(self.why, self.again, self.back)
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
        column.addWidget(self.kept)

    def show_saving(self, saved: bool) -> None:
        self.kept.setText(
            f"Kept for {KEPT_DAYS} days on this computer"
            if saved
            else "Not saved. It is gone when Bear Harness closes."
        )

    def show_mail(self, mail: dict[int, Message]) -> None:
        self.mail = mail
        self._show()

    def filter(self, text: str) -> None:
        self.words = text.casefold().split()
        self._show()

    def _show(self) -> None:
        shown = [
            line
            for line in map(Line, reversed(self.mail.values()))
            if all(w in self._searched(line) for w in self.words)
        ]
        self.table.fill(shown)
        self.none.setVisible(not shown)
        self.none.setText(
            "No message fits. Clear the filter to see all."
            if self.mail
            else "No agent has written to another yet."
        )
        self._show_detail()

    @staticmethod
    def _searched(line: Line) -> str:
        return " ".join([*line.cells(), line.message.text]).casefold()

    def _chosen(self, number: int) -> None:
        self.table.current = number
        self._show_detail()

    def _show_detail(self) -> None:
        message = self.mail.get(self.current)
        self.detail.setVisible(bool(message))
        if not message:
            return
        about = {"answer": "answers", "notice": "is about"}.get(message.kind)
        about = about if message.about else ""
        self.head.setText(
            f"{message.name}: {message.sender or 'Bear Harness'} to "
            f"{message.receiver}"
            + (f", {about} m{message.about}" if about else "")
            + (", asks for approval" if message.kind == "request" else "")
        )
        self.state.setText(receipt(message))
        refresh_state(self.state, SIGNS[message.state][1])
        self.why.setText(reason(message))
        if self.text.toPlainText() != clean(message.text):
            self.text.setPlainText(clean(message.text))
        asks = message.kind == "request"  # only who asks can ask again
        self.again.setVisible(message.state in AGAIN and not asks)
        self.again.setText(AGAIN.get(message.state, ""))
        self.back.setVisible(message.state in BACK)
