"""How an outside agent is started and what it may do, for the About page."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFormLayout, QVBoxLayout, QWidget

from .outside_service import CONTROL
from .theme import S, button, elided, row, wrapped

PLAN = "on its plan"
SILENT = "not measured"  # most programs do not say what they cost
COSTS = {
    PLAN: "Claude Code uses the limits of your Claude plan, so there is no "
    "bill for it here.",
    SILENT: "It did not say what it costs. A limit for the day cannot count "
    "what it does not say.",
}
ABOUT = (
    "This is what it reports itself, about what its provider charges. It "
    "counts for your limit, which is checked before each request."
)


class OutsideFacts(QWidget):
    changed = Signal()  # another program or model is wanted

    def __init__(self) -> None:
        super().__init__()
        self.program, self.command = elided(), elided()
        self.command.show_code()
        self.model, self.talk, self.cost = elided(), elided(), elided()
        self.change = button("Change program…", self.changed.emit)
        self.control, self.note = wrapped(), wrapped()
        self.form = QFormLayout()
        self.form.setSpacing(S["gap"])
        for title, field in (
            ("Program", self.program),
            ("Command", self.command),
            ("Model", self.model),
            ("Its own chat", self.talk),
            ("", row(self.change, None)),
            ("Cost today", self.cost),
        ):
            self.form.addRow(title, field)
        whole = QVBoxLayout(self)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.setSpacing(S["gap-group"])
        whole.addLayout(self.form)
        whole.addWidget(self.note)
        whole.addWidget(self.control)

    def show_busy(self, busy: bool) -> None:
        self.change.setEnabled(not busy)
        self.change.setToolTip(
            "It is at work. Press Stop first."
            if busy
            else "Another kind of program starts a new conversation"
        )

    def show_agent(self, agent, cost: str) -> None:
        """``agent`` is an AgentProfile."""
        if not (setup := agent.outside):
            return
        self.program.setText(setup.title)
        self.command.setText(setup.command)
        self.model.setText(setup.model or "As set in the program")
        self.form.setRowVisible(self.model, setup.kind == "claude")
        self.talk.setText(
            "Goes on after a restart" if setup.session else "Not started yet"
        )
        self.cost.setText(cost)
        self.note.setText(COSTS.get(cost, ABOUT))
        self.control.setText(CONTROL[setup.kind])
