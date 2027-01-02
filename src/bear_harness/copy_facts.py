"""Where an agent works, on the page with its settings."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QVBoxLayout, QWidget

from .copy_shelf import CopyInfo
from .team import AgentProfile
from .theme import S, button, group_heading, label, row, wrapped

OWN_COPY = "Work in its own copy of the project"
SHARED = (
    "It works in the project folder, as you do. Its edits are in the project "
    "as soon as they are approved."
)
OWN = (
    "Its edits and commands change only its copy. Nothing of it gets into the "
    "project until you bring it in. A command can still reach files outside "
    "the copy."
)


def news(info: CopyInfo | None) -> str:
    """How many files wait for the user, in a few words."""
    if not info or not info.changed:
        return ""
    count = len(info.changed)
    return f"{count} file{'' if count == 1 else 's'} to bring in"


class CopyFacts(QWidget):
    chosen = Signal(bool)  # whether it works in a copy from now on
    wanted = Signal()  # to see what is in the copy

    def __init__(self) -> None:
        super().__init__()
        self.own = QCheckBox(OWN_COPY)
        self.own.clicked.connect(self.chosen)
        self.note = wrapped()
        self.look = button("Changes in its copy…", self.wanted.emit)
        self.count = label(dim=True)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(S["gap"])
        column.addWidget(group_heading("Where it works"))
        column.addWidget(self.own)
        column.addWidget(self.note)
        column.addLayout(row(self.look, self.count, None))

    def show_copy(
        self, agent: AgentProfile, info: CopyInfo | None, busy: bool
    ) -> None:
        self.own.setChecked(agent.own_copy)
        self.own.setEnabled(not busy)
        self.own.setToolTip("Wait until it is done, or stop it" * busy)
        self.note.setText(OWN if agent.own_copy else SHARED)
        self.look.setVisible(bool(info))
        self.count.setText(news(info))
        self.count.setVisible(bool(info))
