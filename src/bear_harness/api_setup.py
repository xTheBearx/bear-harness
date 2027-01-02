"""Set up an API agent: the provider, its key, a model and the limit."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QLineEdit,
)

from .agent_about import TaskBox
from .agent_roles import LeadField, RoleField
from .api_fields import KeyField, LimitField, ModelField
from .api_jobs import Check
from .api_prices import listed
from .api_service import ADDRESSES, PROVIDERS, ApiSetup
from .copy_facts import OWN, OWN_COPY
from .frames import Framed
from .roles import role_problem
from .sites import SiteError
from .spending import set_limit, spending
from .team import AgentProfile
from .theme import S, button, label, refresh_state, row, wrapped
from .theme_style import Options
from .work_button import WorkButton

ABOUT = {
    "anthropic": "Claude, paid by use with a key from the Anthropic Console.",
    "openai": "Any address that speaks it, as its provider writes it. Most "
    "end in /v1.",
    "local": "A model that runs here. Ollama uses http://localhost:11434, and "
    "llama.cpp http://localhost:8080.",
}


class ApiWindow(Framed):
    """One form. An agent can be added once its address has answered."""

    def __init__(self, host, agent: AgentProfile | None = None) -> None:
        self.agent = agent  # one that is changed, not a new one
        title = f"Change {agent.name}" if agent else "New API agent"
        super().__init__(host, title)
        self.host = host
        self.jobs = host.api_jobs
        self.state = ""  # "check", "ok", "bad" or "keep"
        self._asked: ApiSetup | None = None  # what is being checked
        self._fields()
        self._lay_out()
        self._buttons()
        self.show_agent(agent)
        self._connect()
        self.jobs.look_for_store()
        self.resize(S["page-fit"] * 3 // 4, self.minimumSizeHint().height())
        (self.key.secret if agent else self.provider).setFocus()

    # --- layout -------------------------------------------------------------

    def _fields(self) -> None:
        self.provider = Options(list(PROVIDERS.values()), "Provider")
        self.about = wrapped()
        self.url = QLineEdit()
        self.url.setAccessibleName("Address")
        self.key = KeyField()
        self.model = ModelField()
        self.checking = WorkButton("Check", self._check, "Checking…")
        self.check = self.checking.press
        self.check.setToolTip("Ask for the list of models. It costs nothing")
        self.name = QLineEdit(placeholderText="writer")
        self.duty, self.lead = RoleField(), LeadField()
        self.host.offer_leads(self.lead)
        self.copy = QCheckBox(OWN_COPY)
        self.copy.setToolTip(OWN)
        self.task = TaskBox()
        self.task.setPlaceholderText("Writes the documentation")
        self.limit = LimitField(spending().limit)
        self.reads = wrapped()
        self.problem = wrapped(dim=False)
        self.problem.setAccessibleName("Result of the check")

    def _lay_out(self) -> None:
        self.form = QFormLayout()
        self.form.setSpacing(S["gap"])
        model = self.checking.beside(self.model)
        model.setStretch(0, 1)
        # Its prices stand below, so the button stays at the first line.
        model.setAlignment(self.checking, Qt.AlignmentFlag.AlignTop)
        self.check.setFixedHeight(self.model.typed.sizeHint().height())
        per_day = row(self.limit, label("for all API agents", dim=True), None)
        for title, field in (
            ("Provider", self.provider),
            ("", self.about),
            ("Address", self.url),
            ("Key", self.key),
            ("Model", model),
            ("Name", self.name),
            ("Role", self.duty),
            ("Task", self.task),
            ("Reports to", self.lead),
            ("", self.copy),
            ("At most a day", per_day),
        ):
            self.form.addRow(title, field)
        self.per_day = per_day
        column = self.lines("gap-group")
        column.addLayout(self.form)
        column.addWidget(self.reads)
        column.addWidget(self.problem)
        column.addStretch(1)

    def _buttons(self) -> None:
        text = "Save" if self.agent else "Add agent"
        self.adding = WorkButton(text, self._add, "Saving…", primary=True)
        self.add = self.adding.press
        cancel = button("Cancel", self.reject)
        self.add_buttons(None, self.adding, cancel)

    def _connect(self) -> None:
        self.provider.currentIndexChanged.connect(self._provider_chosen)
        self.url.textChanged.connect(self._edited)
        self.key.edited.connect(self._edited)
        self.model.chosen.connect(self._show_state)
        for changed in (self.duty.edited, self.lead.list.currentIndexChanged):
            changed.connect(
                lambda *_: QTimer.singleShot(0, self, self.fit_words)
            )
        self.jobs.store.connect(self.key.show_store)
        self.jobs.checked.connect(self._checked)
        self.jobs.kept.connect(self._kept)

    # --- what is filled in --------------------------------------------------

    def show_agent(self, agent: AgentProfile | None) -> None:
        setup = agent.api if agent else None
        name = setup.provider if setup else "anthropic"
        self.provider.setCurrentIndex(list(PROVIDERS).index(name))
        self._provider_chosen()
        mine = (self.name, self.duty, self.task, self.lead, self.copy)
        for field in mine:
            self.form.setRowVisible(field, not agent)
        if setup:
            self.url.setText(setup.url)
            self.key.show_variable(setup.variable)
            self.model.show_setup(setup)
        self._edited()

    def _provider(self) -> str:
        return list(PROVIDERS)[self.provider.currentIndex()]

    def _provider_chosen(self, _index: int = 0) -> None:
        name = self._provider()
        self.about.setText(ABOUT[name])
        self.url.setText(ADDRESSES[name])
        self.key.show_provider(name)
        self.form.setRowVisible(self.url, name != "anthropic")
        self.form.setRowVisible(self.key, name != "local")
        self.form.setRowVisible(self.per_day, name != "local")
        self.model.clear()
        self._edited()

    def _edited(self, *_) -> None:
        """What was checked no longer counts."""
        if self.state == "check":
            self.jobs.stop()
        self.state, self._asked = "", None
        self.checking.rest()
        self.problem.setText("")
        self._show_state()

    def _setup(self) -> ApiSetup:
        """Raises SiteError or ValueError if the fields cannot be used."""
        return ApiSetup(
            self._provider(),
            self.url.text(),
            variable=self.key.variable(),
        )

    def _show_state(self) -> None:
        ready = self.state == "ok" and bool(self.model.name())
        self.add.setEnabled(ready)
        self.add.setToolTip("" if ready else "Press Check first.")
        self.add.setDefault(ready)
        self.check.setDefault(not ready)
        self._show_model()

    def _show_model(self) -> None:
        setup = None
        try:
            setup = self.model.apply(self._setup())
            place = f"goes to {setup.host}"
            if setup.local:
                place = "stays on this computer"
            self.reads.setText(
                f"What this agent reads in your project {place}. Its edits "
                "and commands wait for an approval."
            )
        except (SiteError, ValueError):
            self.reads.setText("")
        known = not setup or not setup.model or listed(setup)
        self.model.ask_price(self.state == "ok" and not known)
        QTimer.singleShot(0, self, self.fit_words)

    # --- check and add ------------------------------------------------------

    def say(self, text: str, ok: bool) -> None:
        self.problem.setText(f"{'✓' if ok else '✕'} {text}")
        refresh_state(self.problem, "pass" if ok else "fail")

    def _check(self) -> None:
        try:
            setup = self._setup()
        except (SiteError, ValueError) as e:
            self.say(str(e), False)
            return
        self._edited()
        self.state, self._asked = "check", setup
        self.checking.start()
        self._show_state()
        self.jobs.check(setup, self._typed(setup))

    def _typed(self, setup: ApiSetup) -> str:
        """A new key. One that is still in a hidden field does not count."""
        return "" if setup.local or setup.variable else self.key.typed()

    def _checked(self, setup: ApiSetup, result: Check) -> None:
        if setup is not self._asked:
            return  # something else was filled in meanwhile
        self.state = "ok" if result.ok else "bad"
        self.checking.end(result.ok)
        if result.ok:
            self.model.show_models(result.models)
        self.say(result.text, result.ok)
        self._show_state()
        if result.ok:
            self.model.setFocus()

    def _add(self) -> None:
        name = self.name.text().strip()
        problem = self.host.agent_problem(name) or role_problem(
            self.duty.role()
        )
        problem = "" if self.agent else problem
        if problem:
            self.say(problem, False)
            self.name.setFocus()
            return
        setup = self._setup()
        if typed := self._typed(setup):
            self._keep(True)
            self.jobs.keep(setup.host, typed)
        else:
            self._finish("")

    def _keep(self, busy: bool) -> None:
        """Nothing can change while the key goes into its place."""
        self.state = "keep" if busy else "ok"
        self.adding.start() if busy else self.adding.rest()
        for part in (self.provider, self.url, self.key, self.model, self.check):
            part.setEnabled(not busy)

    def _kept(self, problem: str) -> None:
        if self.state == "keep":
            self._keep(False)
            self._finish(problem)

    def _finish(self, news: str) -> None:
        setup = self.model.apply(self._setup())
        name = self.name.text().strip()
        task = self.task.toPlainText().strip()
        try:
            if not setup.local:
                set_limit(self.limit.value())
            if self.agent:
                self.host.change_api_agent(self.agent, setup)
            else:
                agent = AgentProfile(name, "", task, api=setup)
                agent.duty = self.duty.role()
                self.host.add_agent(agent)
                self.host.begin_under(name, self.lead.lead())
                self.host.begin_copy(name, self.copy.isChecked())
        except (OSError, ValueError) as e:
            self.say(f"Nothing was changed: {e}", False)
            self._show_state()
            return
        self.accept()
        if news:
            self.host.assistant.add_problem(news, False)

    def done(self, result: int) -> None:
        self._edited()
        for signal, slot in (
            (self.jobs.store, self.key.show_store),
            (self.jobs.checked, self._checked),
            (self.jobs.kept, self._kept),
        ):
            signal.disconnect(slot)
        self.host.api_setup = None
        super().done(result)
        self.deleteLater()

    def closeEvent(self, event) -> None:
        self.reject()
        event.accept()
