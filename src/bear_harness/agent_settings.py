"""A window with everything that is set for one agent, open or not."""

from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout, QWidget

from .agent_about import AboutAgent
from .page_window import Framed
from .team import AgentProfile
from .theme import S, button, elided


class AgentSettings(Framed):
    """The About page of the Assistant panel, for any agent."""

    def __init__(self, host, agent: AgentProfile) -> None:
        super().__init__(host, f"Settings of {agent.name}")
        self.host, self.agent = host, agent
        self.about = AboutAgent()
        holder = QWidget(objectName="log")
        column = QVBoxLayout(holder)
        column.setContentsMargins(*([S["dialog-margin"]] * 4))
        column.addWidget(self.about)
        self.body.addWidget(holder, 1)
        note = elided(
            "Name, role, task and website count once saved.", dim=True
        )
        close = button("Close", self.reject)
        self.add_buttons(note, close)

    def fit(self) -> None:
        """Be as tall as what is shown, if the screen has room for it."""
        width = S["page-fit"] * 3 // 4
        inner = self.about.widget()
        around = 2 * S["dialog-margin"] + 2 * S["dialog-title"] + S["gap"]
        inside = inner.layout()
        # Without text that wraps, Qt knows no height for a width.
        tall = inside.totalHeightForWidth(width)
        wanted = max(tall, inside.totalSizeHint().height()) + around
        room = self.screen().availableGeometry().height() * 9 // 10
        self.resize(width, min(wanted, room))

    def done(self, result: int) -> None:
        self.host.settings_windows.remove(self)
        super().done(result)
        self.deleteLater()

    def closeEvent(self, event) -> None:
        self.reject()
        event.accept()
