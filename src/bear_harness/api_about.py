"""What an API agent works with and what it costs, for the About page."""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import QFormLayout, QVBoxLayout, QWidget

from .api_fields import LimitField
from .api_keys import key_place
from .spending import Spending
from .theme import S, allow, button, elided, group_heading, row, wrapped
from .ui import AT_WORK


class ApiFacts(QWidget):
    """Model, address, key and cost, and the limit for all API agents."""

    changed = Signal()  # another model or key is wanted
    limited = Signal(float)  # a new limit for the day

    def __init__(self) -> None:
        super().__init__()
        self.model, self.host, self.key = elided(), elided(), elided()
        self.cost, self.total = elided(), elided()
        self.limit = LimitField(0)
        self.change = button("Change model or key…", self.changed.emit)
        self.change.setToolTip("The chat starts again with the new settings")
        self.note = wrapped()
        self.limit.setKeyboardTracking(False)
        self.limit.valueChanged.connect(self.limited)
        self._lay_out()

    def _lay_out(self) -> None:
        self.form = QFormLayout()
        self.form.setSpacing(S["gap"])
        for title, field in (
            ("Model", self.model),
            ("Address", self.host),
            ("Key", self.key),
            ("", row(self.change, None)),
            ("Cost today", self.cost),
        ):
            self.form.addRow(title, field)
        self.shared = QWidget()
        shared = QFormLayout()
        shared.setSpacing(S["gap"])
        shared.addRow("Spent today", self.total)
        shared.addRow("At most a day", row(self.limit, None))
        column = QVBoxLayout(self.shared)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(S["gap"])
        column.addWidget(group_heading("All API agents"))
        column.addLayout(shared)
        whole = QVBoxLayout(self)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.setSpacing(S["gap-group"])
        whole.addLayout(self.form)
        whole.addWidget(self.note)
        whole.addWidget(self.shared)

    def show_busy(self, busy: bool) -> None:
        allow(self.change, not busy, AT_WORK)

    def show_agent(self, agent, cost: str, now: Spending) -> None:
        """``agent`` is an AgentProfile. Nothing shows for a website agent."""
        if not (setup := agent.api):
            return
        self.model.setText(setup.model)
        self.host.setText(setup.host)
        self.key.setText(key_place(setup))
        self.cost.setText(cost)
        self.note.setVisible(cost == "not measured")
        self.note.setText(
            "The price of this model is not known, so a limit cannot count "
            "it. You can enter the price under “Change model or key”."
        )
        self.shared.setVisible(not setup.local)
        self.total.setText(str(now.total))
        if not self.limit.hasFocus():
            blocker = QSignalBlocker(self.limit)
            self.limit.setValue(now.limit)
            blocker.unblock()
