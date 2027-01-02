"""What is set for one agent: name, task, website and who presses send."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFormLayout,
    QLineEdit,
    QPlainTextEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .send_switch import SendSwitch, send_note
from .sites import PLACES, Site
from .team import AgentProfile
from .theme import S, button, elided, label, refresh_state, row


def wrapped(text: str = "", *, dim: bool = True):
    out = label(text, dim=dim)
    out.setWordWrap(True)
    return out


class TaskBox(QPlainTextEdit):
    """A few lines on what an agent is for."""

    def __init__(self) -> None:
        super().__init__(objectName="detail")
        self.setAccessibleName("Task")
        self.setPlaceholderText("Reviews my changes before I commit")
        self.setTabChangesFocus(True)
        self.setFixedHeight(3 * S["list-row"])


class AboutAgent(QScrollArea):
    """The second page of the Assistant panel."""

    saved = Signal(str, str)  # a new name and task
    send_chosen = Signal(str)
    page_wanted = Signal()
    removed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setAccessibleName("About this agent")
        self.agent: AgentProfile | None = None
        self.name = QLineEdit()
        self.task = TaskBox()
        self.site = elided()
        self.place = elided()
        self.sender = SendSwitch()
        self.note = wrapped()
        self.problem = wrapped(dim=False)
        refresh_state(self.problem, "fail")
        self.problem.hide()
        self.save = button("Save", self._save)
        self.page = button("Show page", self.page_wanted.emit)
        self.remove = button("Remove agent…", self.removed.emit)
        self.name.textChanged.connect(self._edited)
        self.name.returnPressed.connect(self._save)
        self.task.textChanged.connect(self._edited)
        self.sender.chosen.connect(self.send_chosen)
        self._lay_out()

    def _lay_out(self) -> None:
        form = QFormLayout()
        form.setSpacing(S["gap"])
        for title, field in (
            ("Name", self.name),
            ("Task", self.task),
            ("", row(self.save, None)),
            ("Website", self.site),
            ("Open in", self.place),
        ):
            form.addRow(title, field)
        inner = QWidget(objectName="log")
        column = QVBoxLayout(inner)
        column.setContentsMargins(0, 0, S["gap"], 0)
        column.setSpacing(S["gap"])
        column.addLayout(form)
        column.insertWidget(1, self.problem)
        column.addWidget(label("Who presses send", strong=True))
        column.addWidget(self.sender)
        column.addWidget(self.note)
        column.addLayout(row(self.page, self.remove, None))
        column.addStretch(1)
        self.setWidgetResizable(True)
        self.setWidget(inner)

    def show_agent(self, agent: AgentProfile, site: Site | None) -> None:
        """Keep what is being typed if this is still the same agent."""
        if agent is not self.agent or not self.save.isEnabled():
            self.agent = agent
            self.name.setText(agent.name)
            self.task.setPlainText(agent.task)
            self._edited()
        self.site.setText(site.name if site else "None yet")
        self.place.setText(PLACES[site.open_in] if site else "")
        self.sender.show_site(site)
        self.note.setText(send_note(site))
        self.page.setEnabled(bool(site))
        self.remove.setVisible(agent.kept)

    def show_problem(self, text: str) -> None:
        self.problem.setText(f"✕ {text}")
        self.problem.setVisible(bool(text))

    def _changes(self) -> tuple[str, str]:
        return self.name.text().strip(), self.task.toPlainText().strip()

    def _edited(self) -> None:
        if not self.agent:
            return
        now = (self.agent.name, self.agent.task)
        self.save.setEnabled(self._changes() != now or not self.agent.kept)
        self.save.setToolTip("Keep this agent for the next start as well")
        self.problem.hide()

    def _save(self) -> None:
        if self.save.isEnabled():
            self.saved.emit(*self._changes())
