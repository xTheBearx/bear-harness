"""The forms in the setup window of a website agent."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from .agent_about import TaskBox
from .agent_roles import LeadField, RoleField
from .browser_pane import LATER, STATES
from .chat import LABELS
from .copy_facts import OWN, OWN_COPY
from .roles import role_problem
from .send_switch import SendSwitch, send_note
from .sites import Site, SiteError, load_site, site_names
from .team import free_name
from .theme import (
    Combo,
    Dot,
    S,
    allow,
    button,
    group_heading,
    label,
    refresh_state,
    row,
    wrapped,
)

OTHER = "Another website…"
STEPS = ("Website", "Sign in", "Check the page", "Test message")


class StepList(QWidget):
    """Where the setup stands."""

    def __init__(self) -> None:
        super().__init__()
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(S["gap"])
        self.signs = [label() for _ in STEPS]
        for sign in self.signs:
            column.addWidget(sign)

    def show_step(self, step: int, ready: bool, careful: bool) -> None:
        """Without ``careful``, the last two steps are left out."""
        for index, sign in enumerate(self.signs):
            done = index < step or ready
            mark = "✓" if done else "▸" if index == step else "·"
            sign.setText(f"{mark}  {STEPS[index]}")
            sign.setProperty("strong", index == step)
            sign.setProperty("dim", index > step and not done)
            refresh_state(sign, "pass" if done else "")
            sign.style().polish(sign)
            sign.setVisible(index < 2 or careful)


@dataclass
class Choice:
    """What the first form was filled in with."""

    site: Site
    new_site: bool
    name: str
    task: str
    changed: bool  # whether the website is not saved like this yet
    duty: str = ""  # its role
    lead: str = ""  # who it reports to, or "" for the user
    own_copy: bool = False  # whether it gets a copy of the project


def site_name(url: str) -> str:
    """A name for a website, made from its address."""
    parts = urlsplit(url)
    host = (parts.hostname or "").removeprefix("www.")
    if parts.port:
        host += f"-{parts.port}"
    base = re.sub(r"[^a-z0-9]+", "-", host.lower()).strip("-")
    return free_name(base or "website", set(site_names()))


class WebsiteForm(QWidget):
    """Which website, what the agent is called and who presses send."""

    def __init__(self, first: str) -> None:
        super().__init__()
        self.sites = Combo()
        self.sites.setAccessibleName("Website")
        self.sites.addItems([*site_names(), OTHER])
        self.url = QLineEdit(placeholderText="https://")
        self.work = QCheckBox("I sign in with a smart card or work account")
        self.work.setToolTip("The website then opens in its own Edge window")
        self.name = QLineEdit(placeholderText="reviewer")
        self.duty, self.lead = RoleField(), LeadField()
        self.task = TaskBox()
        self.sender = SendSwitch()
        self.note = wrapped()
        self.careful = QCheckBox("Check the page and send a test message")
        self.careful.setToolTip(
            "Without it, the agent is ready once its message box is there"
        )
        self.copy = QCheckBox(OWN_COPY)
        self.copy.setToolTip(OWN)
        self._lay_out()
        self.sites.currentIndexChanged.connect(self._chosen)
        self.sender.chosen.connect(self._say)
        self.sites.setCurrentText(first)
        self._chosen()

    def _lay_out(self) -> None:
        self.form = QFormLayout()
        self.form.setSpacing(S["gap"])
        for title, field in (
            ("Website", self.sites),
            ("Address", self.url),
            ("", self.work),
            ("Name", self.name),
            ("Role", self.duty),
            ("Task", self.task),
            ("Reports to", self.lead),
        ):
            self.form.addRow(title, field)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(S["gap"])
        column.addLayout(self.form)
        column.addWidget(group_heading("Who presses send"))
        column.addWidget(self.sender)
        column.addWidget(self.note)
        column.addWidget(self.careful)
        column.addWidget(self.copy)
        column.addWidget(
            wrapped(
                "What this agent reads in your project goes to the website. "
                "Its edits and commands wait for an approval."
            )
        )
        column.addStretch(1)

    def _chosen(self, _index: int = 0) -> None:
        new = self.sites.currentText() == OTHER
        for field in (self.url, self.work):
            self.form.setRowVisible(field, new)
        self._site = None
        if not new:
            try:
                self._site = load_site(self.sites.currentText())
            except SiteError:
                pass  # said when the form is used
        blank = Site("new", "https://new.invalid") if new else None
        self.sender.show_site(self._site or blank)
        self._say()

    def _say(self, *_) -> None:
        self.note.setText(send_note(self._site, self.sender.submit))

    def add(self, site: Site) -> None:
        """A new website is one of the list from now on."""
        self.sites.insertItem(0, site.name)
        self.sites.setCurrentIndex(0)

    def read(self) -> Choice:
        """What was filled in. Raises ValueError or SiteError."""
        new = self.sites.currentText() == OTHER
        if new:
            url = self.url.text().strip()
            if not url:
                raise ValueError("Enter the address of the website.")
            url = url if "://" in url else f"https://{url}"
            place = "edge" if self.work.isChecked() else "app"
            site = Site(site_name(url), url, open_in=place)
        else:
            site = load_site(self.sites.currentText())
        changed = new or site.submit != self.sender.submit
        site.submit = self.sender.submit
        name, task = self.name.text().strip(), self.task.toPlainText().strip()
        duty = self.duty.role()
        if problem := role_problem(duty):
            raise ValueError(problem)
        place = (self.lead.lead(), self.copy.isChecked())
        return Choice(site, new, name, task, changed, duty, *place)


class SignInForm(QWidget):
    """Waits for the message box, which shows that the user is signed in."""

    picked = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.late = False
        self.words = wrapped(dim=False)
        self.pick = button(
            "Pick the message box", lambda: self.picked.emit("input")
        )
        self.pick.setToolTip("Click the message box on the page")
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(S["gap"])
        column.addWidget(self.words)
        column.addLayout(row(self.pick, None))
        column.addWidget(
            wrapped(
                "The sign-in is kept for this website in a folder of its own. "
                "Other agents on the same website use it too."
            )
        )
        column.addStretch(1)
        self.show_report({})

    def show_report(self, report: dict) -> None:
        """Say what the window waits for. A page that is signed out has no
        message box either, so the two are told apart as well as possible."""
        found = report.get("input") == "found"
        self.pick.setVisible(bool(report) and not found)
        if not report or not (report["host"] or self.late):
            words = "◐ Waiting for the page…"
        elif found:
            words = "✓ The message box is there."
        elif not report["on_site"]:
            words = (
                f"The page is on {report['host'] or 'an empty page'}. If you "
                "are signing in, carry on there. If this is the chat already, "
                "pick the message box."
            )
        elif report.get("sign_in"):
            words = (
                "Sign in on the page, as you would in any browser. The agent "
                "is ready as soon as the message box is there."
            )
        elif self.late:
            words = (
                "The message box was not found. If the page wants you to sign "
                "in or to answer something, do that first. Otherwise pick the "
                "box. You then check the page and send a short test."
            )
        else:
            words = "◐ Looking for the message box…"
        self.words.setText(words)

    def show_late(self, report: dict) -> None:
        """The page had time enough to show its message box."""
        self.late = True
        self.show_report(report)


class PartsForm(QWidget):
    """Which parts of the page were found."""

    picked = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(S["gap"])
        column.addWidget(
            wrapped(
                "These parts of the page are needed. They have an outline "
                "there.",
                dim=False,
            )
        )
        self.parts = {}
        for part, title in LABELS.items():
            light, state, pick = Dot(), label(dim=True), button("Pick")
            pick.setAccessibleName(f"Pick {title.lower()}")
            pick.clicked.connect(lambda _=False, p=part: self.picked.emit(p))
            self.parts[part] = (light, state, pick)
            column.addLayout(
                row(light, label(title, strong=True), state, None, pick)
            )
        column.addWidget(
            wrapped(
                "The send button and the reply text often show up only during "
                "the test. If a part is wrong, press Pick and click it on the "
                "page."
            )
        )
        column.addStretch(1)

    def show_report(self, report: dict) -> None:
        for part, (light, state, _) in self.parts.items():
            found = report.get(part, "missing")
            color, text = LATER.get((part, found)) or STATES[found]
            light.set(color)
            state.setText(text)

    def show_picking(self, picking: str) -> None:
        for part, (_, _, pick) in self.parts.items():
            pick.setText("Cancel" if part == picking else "Pick")
            allow(
                pick,
                not picking or part == picking,
                "Finish the pick that is open, or press Cancel.",
            )


class TrialForm(QWidget):
    """Sends a short message and shows what came back."""

    def __init__(self) -> None:
        super().__init__()
        self.words = wrapped(dim=False)
        self.result = wrapped(dim=False)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(S["gap"])
        column.addWidget(self.words)
        column.addWidget(self.result)
        column.addStretch(1)
