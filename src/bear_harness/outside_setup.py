"""Set up an agent that is a program of its own on this computer."""

from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QFrame,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from .agent_about import TaskBox
from .agent_roles import LeadField, RoleField
from .copy_facts import OWN, OWN_COPY
from .outside_jobs import Found
from .outside_service import CONTROL, KINDS, OutsideSetup
from .page_window import Framed
from .roles import role_problem
from .sites import SiteError
from .team import AgentProfile
from .theme import Combo, S, button, label, refresh_state, row, wrapped

ASK = (
    "Press Check. Bear Harness looks whether the program is there and signed "
    "in. It sends nothing."
)


class CommandLine(QWidget):
    """A command for the user to run in a terminal, with a Copy button."""

    def __init__(self) -> None:
        super().__init__()
        self.text = QLineEdit(readOnly=True)
        self.text.setAccessibleName("Command for a terminal")
        self.copy = button("Copy", self._copy)
        self.setLayout(row(self.text, self.copy))
        self.hide()

    def show_command(self, command: str) -> None:
        self.text.setText(command)
        self.copy.setText("Copy")
        self.setVisible(bool(command))

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self.text.text())
        self.copy.setText("✓ Copied")


class OutsideWindow(Framed):
    """One form. An agent can be added once its program has answered."""

    def __init__(self, host, agent: AgentProfile | None = None) -> None:
        self.agent = agent  # one that is changed, not a new one
        title = f"Change {agent.name}" if agent else "New outside agent"
        super().__init__(host, title)
        self.host = host
        self.state = ""  # "check", "ok" or "bad"
        self._fields()
        self._lay_out()
        self._buttons()
        self._show_agent()
        self._connect()
        self.resize(S["page-fit"] * 3 // 4, self.sizeHint().height())
        self.kind.setFocus()

    # --- layout ---------------------------------------------------------------

    def _fields(self) -> None:
        self.kind = Combo()
        self.kind.setAccessibleName("Program")
        for name, known in KINDS.items():
            self.kind.addItem(known.title, name)
        self.command = QLineEdit()
        self.command.setAccessibleName("Command")
        self.command.setToolTip(
            "As you would type it in a terminal. Use the whole path if it is "
            "not found"
        )
        self.model = QLineEdit(placeholderText="As set in Claude Code")
        self.model.setAccessibleName("Model")
        self.name = QLineEdit(placeholderText="builder")
        self.duty, self.lead = RoleField(), LeadField()
        self.host.offer_leads(self.lead)
        self.task = TaskBox()
        self.task.setPlaceholderText("Builds new features and tests them")
        self.copy = QCheckBox(OWN_COPY)
        self.copy.setToolTip(OWN)
        self.copy.setChecked(True)
        self.control, self.terms = wrapped(dim=False), wrapped()
        self.problem = wrapped(dim=False)
        self.problem.setAccessibleName("Result of the check")
        self.fix = CommandLine()

    def _lay_out(self) -> None:
        self.form = QFormLayout()
        self.form.setSpacing(S["gap"])
        for title, field in (
            ("Program", self.kind),
            ("Command", self.command),
            ("Model", self.model),
            ("Name", self.name),
            ("Role", self.duty),
            ("Task", self.task),
            ("Reports to", self.lead),
            ("", self.copy),
        ):
            self.form.addRow(title, field)
        holder = QFrame(objectName="centre")
        column = QVBoxLayout(holder)
        column.setContentsMargins(*([S["dialog-margin"]] * 4))
        column.setSpacing(S["gap-group"])
        column.addLayout(self.form)
        column.addWidget(label("What you can stop", strong=True))
        for part in (self.control, self.terms, self.problem, self.fix):
            column.addWidget(part)
        column.addStretch(1)
        self.body.addWidget(holder, 1)

    def _buttons(self) -> None:
        self.check = button("Check", self._check)
        self.check.setToolTip("Look whether it is there and signed in")
        self.add = button("", self._add, primary=True)
        cancel = button("Cancel", self.reject)
        self.add_buttons(None, self.check, self.add, cancel)

    def _connect(self) -> None:
        self.kind.currentIndexChanged.connect(self._kind_chosen)
        self.command.textChanged.connect(self._edited)
        for changed in (self.duty.edited, self.lead.list.currentIndexChanged):
            changed.connect(
                lambda *_: QTimer.singleShot(0, self, self.fit_height)
            )
        self.host.outside_jobs.checked.connect(self._checked)

    # --- what is filled in ----------------------------------------------------

    def _show_agent(self) -> None:
        setup = self.agent.outside if self.agent else None
        if setup:
            self.kind.setCurrentIndex(self.kind.findData(setup.kind))
        self._kind_chosen()
        mine = (self.name, self.duty, self.task, self.lead, self.copy)
        for field in mine:
            self.form.setRowVisible(field, not self.agent)
        if setup:
            self.command.setText(setup.command)
            self.model.setText(setup.model)

    def _kind_chosen(self, _index: int = 0) -> None:
        kind = self.kind.currentData()
        known = KINDS[kind]
        self.command.setText(known.program)
        self.command.setPlaceholderText("" if known.program else "opencode acp")
        self.form.setRowVisible(self.model, kind == "claude")
        self.control.setText(CONTROL[kind])
        self.terms.setText(known.terms)
        self._edited()

    def _edited(self, *_) -> None:
        """What was checked no longer counts."""
        self.state = ""
        refresh_state(self.problem, "")
        self.problem.setText(ASK)
        self.fix.show_command("")
        self._show_state()

    def _setup(self) -> OutsideSetup:
        """Raises SiteError if there is no command."""
        kind = self.kind.currentData()
        model = self.model.text().strip() if kind == "claude" else ""
        return OutsideSetup(kind, self.command.text(), model)

    def _show_state(self) -> None:
        busy, ready = self.state == "check", self.state == "ok"
        self.check.setText("◐ Checking…" if busy else "Check")
        refresh_state(self.check, "busy" if busy else "")
        self.add.setText("Save" if self.agent else "Add agent")
        self.add.setEnabled(ready)
        self.add.setToolTip("" if ready else "Press Check first.")
        self.add.setDefault(ready)
        self.check.setDefault(not ready)
        for part in (self.check, self.kind, self.command):
            part.setEnabled(not busy)
        QTimer.singleShot(0, self, self.fit_height)

    # --- check and add --------------------------------------------------------

    def say(self, text: str, ok: bool) -> None:
        self.problem.setText(f"{'✓' if ok else '✕'} {text}")
        refresh_state(self.problem, "pass" if ok else "fail")

    def _check(self) -> None:
        try:
            setup = self._setup()
        except SiteError as e:
            self.say(str(e), False)
            return
        self._edited()
        self.state = "check"
        self._show_state()
        self.host.outside_jobs.check(setup)

    def _checked(self, found: Found) -> None:
        if self.state != "check":
            return  # something else was filled in meanwhile
        self.state = "ok" if found.ok else "bad"
        self.say(found.text, found.ok)
        self.fix.show_command(found.do)
        self._show_state()
        if found.ok and not self.agent:
            self.name.setFocus()

    def _add(self) -> None:
        name, duty = self.name.text().strip(), self.duty.role()
        problem = self.host.agent_problem(name) or role_problem(duty)
        if problem and not self.agent:
            self.say(problem, False)
            self.name.setFocus()
            return
        try:
            if self.agent:
                self.host.change_outside_agent(self.agent, self._setup())
            else:
                task = self.task.toPlainText().strip()
                agent = AgentProfile(name, "", task, outside=self._setup())
                agent.duty = duty
                self.host.add_agent(agent)
                self.host.begin_under(name, self.lead.lead())
                self.host.begin_copy(name, self.copy.isChecked())
        except (OSError, ValueError) as e:
            self.say(f"Nothing was changed: {e}", False)
            return
        self.accept()

    def done(self, result: int) -> None:
        self.host.outside_jobs.checked.disconnect(self._checked)
        self.host.outside_form = None
        super().done(result)
        self.deleteLater()
