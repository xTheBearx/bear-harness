"""How messages between agents look in a conversation."""

from __future__ import annotations

import time

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QVBoxLayout, QWidget

from .after_turn import BROKE, CUT, TURN
from .conversation import TextBlock
from .letters import CHOSEN
from .mail_store import KINDS_OF_LINE, NOTE, STATES, Line, Message
from .theme import S, button, elided, label, refresh_state, row, wrapped

LONG = 700  # characters that show before "Show all"
# The sign and the tone of each state.
SIGNS = {
    "waits": ("·", "busy"),
    "held": ("⚠", "warn"),
    "going": ("◐", "busy"),
    "page": ("⚠", "warn"),
    "sent": ("◐", "busy"),
    "answered": ("✓", "pass"),
    "read": ("✓", "pass"),
    "failed": ("✕", "fail"),
    "unknown": ("⚠", "warn"),
    "withdrawn": ("·", "busy"),
}

# The same, from what the user should see first to what is settled.
PRESSING = (
    *("held", "failed", "unknown", "page", "waits", "going", "sent"),
    *("withdrawn", "answered", "read"),
)


def receipt(message: Message) -> str:
    if message.kind == "request" and message.state == "answered":
        return "✓ Decided"
    return f"{SIGNS[message.state][0]} {STATES[message.state]}"


def reason(message: Message) -> str:
    """Why a message is where it is, if that is not plain."""
    if message.state == "unknown":
        return (
            "Bear Harness stopped while this was on its way. Look on the page "
            "before you send it again."
        )
    if message.state == "waits" and message.why == TURN:
        return f"It goes out once {message.sender} has done its work."
    if message.state == "waits" and message.kind == NOTE:
        return f"It goes along with what {message.receiver} gets next."
    if message.why == CHOSEN:
        return "You went on with this answer."
    if message.state != "held":
        return message.why
    early = f"{message.sender} stopped before its work was done."
    return {
        BROKE: early,
        CUT: early,
        "row": "The two wrote too many messages in a row without you.",
        "restart": "It was waiting when Bear Harness was last closed.",
        "stopped": f"You stopped {message.receiver}.",
    }.get(message.why, "")


def clock(at: float) -> str:
    """The time of a message, with its day if that is not today."""
    then = time.localtime(at)
    today = then[:3] == time.localtime()[:3]
    return time.strftime("%H:%M" if today else "%d %b %H:%M", then)


class MessageCard(QFrame):
    """One message between two agents, with its receipt."""

    def __init__(self, message: Message) -> None:
        super().__init__(objectName="message")
        self.head = head = elided(f"{message.sent_by} to {message.sent_to}")
        head.setProperty("strong", True)
        self.receipt = label("")
        self.why = wrapped()
        self.text = TextBlock(message.text[:LONG])
        self.whole = button("Show all", lambda: self._show_all(message.text))
        self.whole.setVisible(len(message.text) > LONG)
        column = QVBoxLayout(self)
        column.setContentsMargins(*([S["gap"]] * 4))
        column.setSpacing(S["gap"])
        when = label(clock(message.at), dim=True)
        when.setToolTip(f"Message {message.name}")
        line = row(head, when, self.receipt)
        line.setStretch(0, 1)
        column.addLayout(line)
        column.addWidget(self.text)
        column.addLayout(row(self.whole, None))
        column.addWidget(self.why)
        self.show_state(message)

    def _show_all(self, text: str) -> None:
        self.text.setPlainText(text)
        self.whole.hide()

    def show_group(self, messages: list[Message]) -> None:
        """One text that went to several. What needs the user comes first."""
        order = list(PRESSING)
        most = min(messages, key=lambda m: order.index(m.state))
        self.show_state(most)
        names = ", ".join(m.sent_to for m in messages)
        self.head.setText(f"{most.sent_by} to {names}")
        alike = sum(m.state == most.state for m in messages)
        if alike < len(messages):
            count = f"{receipt(most)}, {alike} of {len(messages)}"
            self.receipt.setText(count)

    def show_state(self, message: Message) -> None:
        self.receipt.setText(receipt(message))
        refresh_state(self.receipt, SIGNS[message.state][1])
        why = reason(message)
        self.why.setText(why)
        self.why.setVisible(bool(why))


class HeldCard(QFrame):
    """Messages for an agent that only the user lets out."""

    let_go = Signal(object)  # the numbers of the messages
    withdrawn = Signal(object)
    wanted = Signal()  # the list of messages

    def __init__(self, messages: list[Message]) -> None:
        super().__init__(objectName="card")
        self.messages = messages
        numbers = [m.id for m in messages]
        column = QVBoxLayout(self)
        column.setContentsMargins(*([S["gap"]] * 4))
        column.setSpacing(S["gap"])
        for text in self._words():
            column.addWidget(text)
        self.action = button(
            self._verb(),
            lambda: self.let_go.emit(numbers),
            primary=True,
        )
        drop = button("Withdraw", lambda: self.withdrawn.emit(numbers))
        read = button("Read the messages", self.wanted.emit)
        column.addLayout(row(self.action, drop, None))
        column.addLayout(row(read, None))

    def _in_a_row(self) -> bool:
        return any(m.why == "row" for m in self.messages)

    def _verb(self) -> str:
        if self._in_a_row():
            return "Let them go on"
        unsure = self.messages[0].state == "unknown"
        return "Send again" if unsure else "Deliver"

    def _words(self) -> list[QWidget]:
        count, first = len(self.messages), self.messages[0]
        if self._in_a_row():
            pair = next(m for m in self.messages if m.why == "row")
            return [
                self._title(f"{pair.sender} and {pair.receiver} are paused"),
                wrapped(
                    f"They wrote the most messages in a row that you allow "
                    f"without you. {self._waiting(count)} This keeps two "
                    "agents from answering each other for ever. The number is "
                    "under Rules in the Agents view."
                ),
            ]
        return [
            self._title(self._waiting(count)),
            wrapped(reason(first)),
        ]

    @staticmethod
    def _title(text: str) -> QWidget:
        title = wrapped(text, dim=False)
        title.setProperty("strong", True)
        return title

    def _waiting(self, count: int) -> str:
        name = self.messages[0].receiver
        if self.messages[0].state == "unknown":
            what = f"{count} messages" if count > 1 else "1 message"
            return f"{what} may not have reached {name}"
        return (
            f"{count} messages wait for {name}."
            if count > 1
            else f"1 message waits for {name}."
        )


class Earlier(QWidget):
    """What was said before this chat, once the user wants to see it."""

    def __init__(self, lines: list[Line]) -> None:
        super().__init__()
        self.lines = lines
        self.column = QVBoxLayout(self)
        self.column.setContentsMargins(0, 0, 0, 0)
        self.column.setSpacing(S["gap"])
        self.open = button("Show what was said earlier", self._show)
        self.column.addLayout(row(self.open, None))

    def _show(self) -> None:
        self.open.hide()
        for line in self.lines:
            who = KINDS_OF_LINE[line.kind]
            head = label(f"{clock(line.at)}  {who}".rstrip(), dim=True)
            self.column.addWidget(head)
            self.column.addWidget(TextBlock(line.text))
        self.column.addWidget(
            wrapped("This is from an earlier chat. Only you can see it.")
        )
