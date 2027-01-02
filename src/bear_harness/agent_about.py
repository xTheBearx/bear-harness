"""What is set for one agent: name, task, website and who presses send.

The Assistant panel shows it for the agent in front, and a window of its own
for any other.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import (
    QFormLayout,
    QLineEdit,
    QPlainTextEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .agent_place import PlaceFacts
from .agent_roles import RoleField
from .api_about import ApiFacts
from .copy_facts import CopyFacts
from .outside_about import OutsideFacts
from .send_switch import SendSwitch, send_note
from .sites import PLACES, Site, site_names
from .team import AgentProfile
from .theme import (
    Combo,
    S,
    allow,
    button,
    elided,
    group_heading,
    refresh_state,
    row,
    wrapped,
)


class TaskBox(QPlainTextEdit):
    """A few lines on what an agent is for."""

    def __init__(self) -> None:
        super().__init__(objectName="detail")
        self.setAccessibleName("Task")
        self.setPlaceholderText("Reviews my changes before I commit")
        self.setTabChangesFocus(True)
        self.setFixedHeight(3 * S["list-row"])


@dataclass(frozen=True)
class Facts:
    """What counts once it is saved."""

    name: str
    task: str
    site: str
    duty: str = ""


class AboutAgent(QScrollArea):
    """Everything that can be changed about an agent, in one place."""

    saved = Signal(object)  # the new Facts
    send_chosen = Signal(str)
    page_wanted = Signal()
    removed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setAccessibleName("About this agent")
        self.agent: AgentProfile | None = None
        self.name = QLineEdit()
        self.duty = RoleField()
        self.task = TaskBox()
        self.site = Combo()
        self.site.setAccessibleName("Website")
        self.moves = wrapped()
        self.place = elided()
        self.sender = SendSwitch()
        self.note = wrapped()
        self.api, self.outside = ApiFacts(), OutsideFacts()
        self.stands, self.copy = PlaceFacts(), CopyFacts()
        self.problem = wrapped(dim=False)
        refresh_state(self.problem, "fail")
        self.problem.hide()
        self.save = button("Save", self._save)
        self.page = button("Show page", self.page_wanted.emit)
        self.remove = button("Remove agent…", self.removed.emit)
        self.name.textChanged.connect(self._edited)
        self.name.returnPressed.connect(self._save)
        self.task.textChanged.connect(self._edited)
        self.duty.edited.connect(self._edited)
        self.site.currentIndexChanged.connect(self._edited)
        self.sender.chosen.connect(self.send_chosen)
        self._lay_out()

    def _lay_out(self) -> None:
        form = self.form = QFormLayout()
        form.setSpacing(S["gap"])
        for title, field in (
            ("Name", self.name),
            ("Role", self.duty),
            ("Task", self.task),
            ("Website", self.site),
            ("", self.moves),
            ("", row(self.save, None)),
            ("Open in", self.place),
        ):
            form.addRow(title, field)
        inner = QWidget(objectName="log")
        column = QVBoxLayout(inner)
        column.setContentsMargins(0, 0, S["gap"], 0)
        column.setSpacing(S["gap"])
        column.addLayout(form)
        column.insertWidget(1, self.problem)
        self.web = [group_heading("Who presses send"), self.sender]
        self.web += [self.note, self.page]
        for part in self.web[:-1]:
            column.addWidget(part)
        for part in (self.api, self.outside, self.stands, self.copy):
            column.addWidget(part)
        column.addLayout(row(self.page, self.remove, None))
        column.addStretch(1)
        self.setWidgetResizable(True)
        self.setWidget(inner)

    def show_agent(
        self, agent: AgentProfile, site: Site | None, is_open: bool = True
    ) -> None:
        """Keep what is being typed if this is still the same agent."""
        if agent is not self.agent or not self.save.isEnabled():
            self.agent = agent
            self.name.setText(agent.name)
            self.task.setPlainText(agent.task)
            self.duty.show_role(agent.duty)
            self._list_sites(agent)
            self._edited()
        for field in (self.site, self.place):
            self.form.setRowVisible(field, not agent.pageless)
        for part in self.web:
            part.setVisible(not agent.pageless)
        self.api.setVisible(bool(agent.api))
        self.outside.setVisible(bool(agent.outside))
        self.page.setVisible(is_open and not agent.pageless)
        self.remove.setVisible(agent.kept)
        if not agent.pageless:
            self._show_site(site)

    def _list_sites(self, agent: AgentProfile) -> None:
        blocker = QSignalBlocker(self.site)
        self.site.clear()
        if not agent.pageless:
            self.site.addItems(site_names())
        self.site.setCurrentIndex(self.site.findText(agent.site))
        blocker.unblock()
        self.site.setEnabled(agent.kept)
        self.site.setToolTip(
            ""
            if agent.kept
            else "Save this agent first. Then you can move it to another "
            "website."
        )

    def _show_site(self, site: Site | None) -> None:
        self.place.setText(PLACES[site.open_in] if site else "")
        self.sender.show_site(site)
        self.note.setText(send_note(site))
        allow(self.page, bool(site), "Choose a website for it first.")

    def show_problem(self, text: str) -> None:
        self.problem.setText(f"✕ {text}")
        self.problem.setVisible(bool(text))

    def _changes(self) -> Facts:
        name, task = self.name.text().strip(), self.task.toPlainText().strip()
        site = self.site.currentText() or self.agent.site
        return Facts(name, task, site, self.duty.role())

    def _edited(self) -> None:
        if not self.agent:
            return
        agent, new = self.agent, self._changes()
        now = Facts(agent.name, agent.task, agent.site, agent.duty)
        site = new.site
        allow(self.save, new != now or not agent.kept, "Nothing has changed.")
        self.form.setRowVisible(self.moves, site != self.agent.site)
        self.moves.setText(
            f"Save starts a new chat on {site}. Its AI knows nothing of this "
            "chat, so it is told again who it is with its first request."
        )
        self.save.setToolTip("Keep this agent for the next start as well")
        self.problem.hide()

    def _save(self) -> None:
        if self.save.isEnabled():
            self.saved.emit(self._changes())
