"""The window that hands the work of one agent to another."""

from __future__ import annotations

from PySide6.QtWidgets import QCheckBox, QPlainTextEdit, QVBoxLayout, QWidget

from .frames import Framed
from .theme import Combo, S, allow, button, label, refresh_state, row, wrapped
from .turn_ends import LONGEST

HELP = (
    "This is what the next agent gets: the task, what was said last and the "
    "files that were changed. Change or shorten it as you like."
)
SAME_COPY = (
    "\n\nYou work in the same copy of the project now, so these changes are in "
    "your files."
)
AT_WORK = "{name} is at work. Wait until it is done, or stop it first."


class HandOver(Framed):
    """``host`` is the main window."""

    def __init__(self, host, name: str, others: list[str]) -> None:
        super().__init__(host, f"Hand over the work of {name}")
        self.host, self.name = host, name
        self.ready = self.wanted = False  # the text, which is asked for once
        self.to = Combo()
        self.to.setAccessibleName("Hand it to")
        self.to.addItems(others)
        self.text = QPlainTextEdit(objectName="detail")
        self.text.setAccessibleName("What the next agent gets")
        self.text.setTabChangesFocus(True)
        self.text.textChanged.connect(self._check)
        self.problem = wrapped(dim=False)
        refresh_state(self.problem, "warn")
        self._offer_copy()
        self.stop = button("Stop it", lambda: host.stop_agent(name))
        inner = QWidget()
        lines = QVBoxLayout(inner)
        lines.setContentsMargins(*([S["dialog-margin"]] * 4))
        lines.setSpacing(S["gap"])
        lines.addLayout(row(label("Hand it to"), self.to, None))
        lines.addWidget(wrapped(HELP))
        lines.addWidget(self.text, 1)
        lines.addWidget(self.copy)
        self.body.addWidget(inner, 1)
        self.hand = button("Hand it over", self._hand, primary=True)
        cancel = button("Cancel", self.reject)
        self.add_buttons(self.problem, self.stop, self.hand, cancel)
        self.resize(S["page-fit"] * 3 // 4, 2 * S["side-panel"])
        self.refresh()
        self.to.setFocus()

    def _offer_copy(self) -> None:
        """An agent with a copy of its own can leave that to the next one."""
        self.copy = QCheckBox("Let it go on in the same copy of the project")
        self.copy.setToolTip(
            f"It gets the copy of {self.name}, and {self.name} gets "
            "the other one or a new one"
        )
        has_copy = self.host.has_copy(self.name)
        self.copy.setVisible(has_copy)
        self.copy.setChecked(has_copy)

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
        why = problem or (
            "Its work is still being put together."
            if not self.ready
            else "Write what the other agent has to know."
        )
        allow(self.hand, bool(size and self.ready and not problem), why)

    def _words(self) -> str:
        return self.text.toPlainText().strip()

    def _hand(self) -> None:
        to, words = self.to.currentText(), self._words()
        if self.copy.isChecked() and (
            why := self.host.pass_copy(self.name, to)
        ):
            self.problem.setText(why)
            return
        words += SAME_COPY if self.copy.isChecked() else ""
        self.host.write_to([to], words)
        self.accept()

    def done(self, result: int) -> None:
        self.host.handing = None
        super().done(result)
        self.deleteLater()

    def closeEvent(self, event) -> None:
        self.reject()
        event.accept()
