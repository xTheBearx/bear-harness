"""The window to ask several agents the same and go on with one answer."""

from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QPlainTextEdit,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .conversation import TextBlock
from .frames import Framed
from .letters import CHOSEN
from .mail_store import ASK, Message
from .message_card import SIGNS, clock, reason, receipt
from .theme import (
    Combo,
    S,
    allow,
    button,
    elided,
    label,
    panel,
    refresh_state,
    row,
    wrapped,
)

NEW = "A new question"
HELP = (
    "All of them get the same words and only answer: in that turn they change "
    "no file and run no command. Then you choose the answer to go on with."
)


@dataclass(frozen=True)
class Asked:
    """One question of the user, with what each agent answered."""

    text: str
    at: float
    parts: list[tuple[Message, Message | None]] = field(default_factory=list)


def questions(mail: dict[int, Message]) -> dict[int, Asked]:
    """The questions to several agents, by the number of their first
    message."""
    answers = {m.about: m for m in mail.values() if m.kind == "answer"}
    found: dict[int, Asked] = {}
    for m in mail.values():
        if m.kind == ASK:
            one = found.setdefault(m.about or m.id, Asked(m.text, m.at))
            one.parts.append((m, answers.get(m.id)))
    return found


def column(widget: QWidget, *parts, margin: str = "dialog-margin") -> None:
    lines = QVBoxLayout(widget)
    lines.setContentsMargins(*([S[margin]] * 4))
    lines.setSpacing(S["gap"])
    for part in parts:
        if isinstance(part, QWidget):
            lines.addWidget(part)
        else:
            lines.addLayout(part)


class Answer(QWidget):
    """What one agent said, and the button that goes on with it."""

    chosen = Signal(int)  # the number of the answer

    def __init__(self, asked: Message, answer: Message | None) -> None:
        super().__init__()
        self.shown = (asked, answer)
        name = label(asked.receiver, strong=True)
        state, why = label(receipt(asked)), wrapped(reason(asked))
        refresh_state(state, SIGNS[asked.state][1])
        why.setVisible(bool(why.text()))
        self.go = button(
            "Go on with this answer", lambda: self.chosen.emit(answer.id)
        )
        self.go.setAccessibleName(f"Go on with the answer of {asked.receiver}")
        self.go.setVisible(bool(answer))
        if answer and answer.why == CHOSEN:
            state.setText("✓ You went on with this")
            self.go.hide()
        lines = QVBoxLayout()
        lines.setContentsMargins(*([S["gap"]] * 4))
        lines.setSpacing(S["gap"])
        lines.addLayout(row(name, None, state))
        if answer:
            lines.addWidget(TextBlock(answer.text))
        lines.addWidget(why)
        lines.addLayout(row(self.go, None))
        whole = QVBoxLayout(self)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.addWidget(panel("changes", lines))


class AskSeveral(Framed):
    """``host`` is the main window. It sends, and passes on what changes."""

    def __init__(self, host, names: list[str]) -> None:
        super().__init__(host, "Ask several agents")
        self.host = host
        self.asked: dict[int, Asked] = {}
        self.answers: list[Answer] = []
        self._ahead = False  # the question that was just asked is to show
        self.which = Combo()
        self.which.setAccessibleName("Question")
        self.which.currentIndexChanged.connect(self._show)
        self.checks: dict[str, QCheckBox] = {}
        self.text = QPlainTextEdit(
            objectName="detail", placeholderText="What do you want to know?"
        )
        self.text.setAccessibleName("Your question")
        self.text.setTabChangesFocus(True)
        self.pages = QStackedWidget()
        self.pages.addWidget(self._form())
        self.pages.addWidget(self._answers())
        self._lay_out()
        self.note = elided(dim=True)
        self.ask = button("Ask them", self._ask, primary=True)
        self.add_buttons(self.note, self.ask, button("Close", self.reject))
        self.resize(S["page-fit"] * 3 // 4, 2 * S["side-panel"])
        self.show_names(names)
        self.show_mail(host.mail)
        self.text.setFocus()

    def _lay_out(self) -> None:
        top, margin = QWidget(), S["dialog-margin"]
        column(top, row(label("Question"), self.which))
        top.layout().setContentsMargins(margin, S["gap"], margin, 0)
        self.body.addWidget(top)
        self.body.addWidget(self.pages, 1)

    def _form(self) -> QWidget:
        form, boxes = QWidget(), QWidget(objectName="log")
        column(boxes, margin="gap")
        self.boxes = boxes.layout()
        self.people = self._scrolled(boxes)
        column(form, wrapped(HELP), label("Agents"), self.people, self.text)
        self.text.textChanged.connect(self._check)
        return form

    def show_names(self, names: list[str]) -> None:
        """Agents can come, go and get another name while this is open."""
        if names == list(self.checks):
            return
        ticked = self.names()
        for check in self.checks.values():
            self.boxes.removeWidget(check)
            check.deleteLater()
        self.checks = {name: QCheckBox(name) for name in names}
        for name, check in self.checks.items():
            check.setChecked(name in ticked)
            check.toggled.connect(self._check)
            self.boxes.addWidget(check)
        shown = min(len(names), 5)
        self.people.setFixedHeight(shown * S["list-row"] + 2 * S["gap"])
        self._check()

    @staticmethod
    def _scrolled(inner: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(inner)
        return area

    def _answers(self) -> QWidget:
        inner = QWidget(objectName="log")
        self.list = QVBoxLayout(inner)
        self.list.setContentsMargins(*([S["dialog-margin"]] * 4))
        self.list.setSpacing(S["gap-group"])
        self.question = wrapped(dim=False)
        self.list.addWidget(self.question)
        self.list.addStretch(1)
        return self._scrolled(inner)

    def show_mail(self, mail: dict[int, Message]) -> None:
        """Bring the questions and the one that is shown up to date."""
        asked = questions(mail)
        if not self.which.count() or asked.keys() != self.asked.keys():
            now = self.which.currentData()
            self.which.blockSignals(True)
            self.which.clear()
            self.which.addItem(NEW, 0)
            for number, one in reversed(asked.items()):
                words = " ".join(one.text.split())[:60]
                self.which.addItem(f"{clock(one.at)}  {words}", number)
            wanted = max(asked) if self._ahead and asked else now
            self.which.setCurrentIndex(max(self.which.findData(wanted), 0))
            self.which.blockSignals(False)
            self._ahead = False
        self.asked = asked
        self._show()

    def _show(self, _index: int = 0) -> None:
        one = self.asked.get(self.which.currentData() or 0)
        self.pages.setCurrentIndex(int(bool(one)))
        self.ask.setVisible(not one)
        if one:
            self._show_answers(one)
        self._check()

    def _show_answers(self, one: Asked) -> None:
        self.question.setText(one.text)
        if [a.shown for a in self.answers] == one.parts:
            return
        for answer in self.answers:
            answer.hide()
            answer.deleteLater()
        self.answers = [Answer(*part) for part in one.parts]
        for answer in self.answers:
            answer.chosen.connect(self.host.choose_answer)
            self.list.insertWidget(self.list.count() - 1, answer)

    def names(self) -> list[str]:
        return [n for n, check in self.checks.items() if check.isChecked()]

    def _check(self) -> None:
        one = self.asked.get(self.which.currentData() or 0)
        if one:
            there = sum(bool(answer) for _, answer in one.parts)
            self.note.setText(f"{there} of {len(one.parts)} answered")
            return
        text, count = self.text.toPlainText().strip(), len(self.names())
        why = "Write your question first." if count else "Choose who to ask."
        allow(self.ask, bool(text and count), why)
        self.note.setText(
            "Choose who to ask"
            if not count
            else "Write your question"
            if not text
            else f"{count} agents answer"
            if count > 1
            else "1 agent answers"
        )

    def _ask(self) -> None:
        self._ahead = True
        self.host.ask_agents(self.names(), self.text.toPlainText().strip())
        self.text.clear()

    def done(self, result: int) -> None:
        self.host.asking = None
        super().done(result)
        self.deleteLater()

    def closeEvent(self, event) -> None:
        self.reject()
        event.accept()
