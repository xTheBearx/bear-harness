"""The window that hands the work of one agent to another."""

from __future__ import annotations

from PySide6.QtWidgets import QPlainTextEdit, QVBoxLayout, QWidget

from .page_window import Framed
from .theme import Combo, S, button, label, refresh_state, row, wrapped
from .turn_ends import LONGEST

HELP = (
    "This is what the next agent gets: the task, what was said last and the "
    "files that were changed. Change or shorten it as you like."
)
AT_WORK = "{name} is at work. Wait until it is done, or stop it first."


class HandOver(Framed):
    """``host`` is the main window."""

    def __init__(self, host, name: str, others: list[str]) -> None:
        super().__init__(host, f"Hand over the work of {name}")
        self.host, self.name = host, name
        self.ready = False  # whether the text is there
        self.wanted = False  # whether it was asked for
        self.to = Combo()
        self.to.setAccessibleName("Hand it to")
        self.to.addItems(others)
        self.text = QPlainTextEdit(objectName="detail")
        self.text.setAccessibleName("What the next agent gets")
        self.text.setTabChangesFocus(True)
        self.text.textChanged.connect(self._check)
        self.problem = wrapped(dim=False)
        refresh_state(self.problem, "warn")
        self.stop = button("Stop it", lambda: host.stop_agent(name))
        inner = QWidget()
        lines = QVBoxLayout(inner)
        lines.setContentsMargins(*([S["dialog-margin"]] * 4))
        lines.setSpacing(S["gap"])
        lines.addLayout(row(label("Hand it to"), self.to, None))
        lines.addWidget(wrapped(HELP))
        lines.addWidget(self.text, 1)
        self.body.addWidget(inner, 1)
        self.hand = button("Hand it over", self._hand, primary=True)
        self.add_buttons(
            self.problem, self.stop, self.hand, button("Cancel", self.reject)
        )
        self.resize(S["page-fit"] * 3 // 4, 2 * S["side-panel"])
        self.refresh()
        self.to.setFocus()

    def show_brief(self, text: str) -> None:
        self.ready = True
        self.text.setPlainText(text)

    def refresh(self) -> None:
        """Say whether it can go out now. What an agent has done is known
        when it is done, so the text is put together then."""
        busy = self.host.is_at_work(self.name)
        self.stop.setVisible(busy)
        if busy:
            self.ready = self.wanted = False
        elif not self.wanted:
            self.wanted = True
            self.host.ask_for_brief(self.name)
        self.text.setReadOnly(busy)
        self._check()

    def _check(self) -> None:
        busy, size = self.stop.isVisibleTo(self), len(self._words())
        problem = AT_WORK.format(name=self.name) if busy else ""
        if size > LONGEST:
            problem = f"That is {size} characters. Use at most {LONGEST}."
        self.problem.setText(problem)
        self.hand.setEnabled(bool(size and self.ready and not problem))

    def _words(self) -> str:
        return self.text.toPlainText().strip()

    def _hand(self) -> None:
        self.host.write_to([self.to.currentText()], self._words())
        self.accept()

    def done(self, result: int) -> None:
        self.host.handing = None
        super().done(result)
        self.deleteLater()

    def closeEvent(self, event) -> None:
        self.reject()
        event.accept()
