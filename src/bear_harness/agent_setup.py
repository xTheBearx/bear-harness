"""Set up a website agent: choose the site, and sign in if it asks.

Once the message box is there, the agent is trusted to work. Checking the page
and sending a test are for a page where the box was not found, and for who
wants them. Only the user closes the window.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .agent_check import CloserLook
from .agent_steps import (
    STEPS,
    PartsForm,
    SignInForm,
    StepList,
    TrialForm,
    WebsiteForm,
)
from .page_window import PageWindow
from .sites import SiteError
from .theme import (
    M,
    S,
    allow,
    button,
    elided,
    panel,
    refresh_state,
    row,
    wrapped,
)
from .ui import AT_WORK
from .work_button import WorkButton

SURE = 2  # times in a row that the box has to be there, as pages can move on


class SetupWindow(CloserLook, PageWindow):
    """The steps at the left, the page of the agent at the right."""

    def __init__(self, host, first: str) -> None:
        self.step = 0
        self.test = ""  # "run", "ok" or "bad"
        self.leaving = False
        self.saved = False  # whether the agent is there to stay
        self.careful = False  # whether the page is checked and tested too
        self.seen = 0  # how often the message box was there in a row
        self.report: dict = {}
        self.lead = ""  # who the agent reports to once it is there
        self.copy = False  # whether it then works in a copy of its own
        self.first = first
        super().__init__(host, None, "New website agent")
        self.patience = QTimer(
            self, singleShot=True, interval=3 * M["outcome-ms"]
        )
        self.patience.timeout.connect(lambda: self.site.show_late(self.report))
        self.site.picked.connect(host.pick_part)
        self.parts.picked.connect(host.pick_part)
        self._show_step()
        self.form.name.setFocus()

    # --- layout -------------------------------------------------------------

    def _fill(self) -> None:
        self.state = elided()
        self.blank = wrapped("The website opens here in the next step.")
        self.blank.setAlignment(Qt.AlignmentFlag.AlignCenter)
        right = QWidget()
        column = QVBoxLayout(right)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self.note)
        column.addLayout(self.holder, 1)
        self.holder.addWidget(self.blank)
        line = row(self._side(), right, spacing=0)
        line.setStretch(1, 1)
        self.body.addLayout(line, 1)
        self._buttons()

    def _side(self) -> QFrame:
        column = QVBoxLayout()
        column.setContentsMargins(*([S["dialog-margin"]] * 4))
        column.setSpacing(S["gap"])
        self.signs = StepList()
        column.addWidget(self.signs)
        self.form = WebsiteForm(self.first)
        self.host.offer_leads(self.form.lead)
        self.site, self.parts = SignInForm(), PartsForm()
        self.trial = TrialForm()
        self.forms = QStackedWidget()
        for form in (self.form, self.site, self.parts, self.trial):
            self.forms.addWidget(form)
        self.problem = wrapped(dim=False)
        refresh_state(self.problem, "fail")
        self.problem.hide()
        column.addSpacing(S["gap"])
        column.addWidget(self.problem)
        column.addWidget(self.forms, 1)
        side = panel("setupSide", column)
        side.setFixedWidth(S["side-panel"])
        return side

    def _buttons(self) -> None:
        self.more = button("Check and test…", self._look_closer)
        self.more.setToolTip(
            "See which parts of the page were found, and send a short message"
        )
        self.skip = button("Skip the test", self._finish)
        self.skip.setToolTip("Use this agent without trying it first")
        self.back = button("Back", self._go_back)
        self.going = WorkButton("Next", self._go_on, "Waiting…", primary=True)
        self.go = self.going.press
        self.go.setDefault(True)
        self.cancel = button("Cancel", self.reject)
        self.cancel.setToolTip(
            "Close the page again (Esc). A new website stays in your list"
        )
        self.add_buttons(
            None,
            self.more,
            self.skip,
            self.back,
            self.going,
            self.cancel,
        )

    # --- steps --------------------------------------------------------------

    @property
    def ready(self) -> bool:
        """Whether nothing is left to do here."""
        return self.test == "ok"

    @property
    def at_work(self) -> bool:
        """Whether the agent does something else than the test."""
        busy = self.page and self.page.conversation.busy
        return bool(busy) and self.test != "run"

    def _show_step(self) -> None:
        self.signs.show_step(self.step, self.ready, self.careful)
        self.forms.setCurrentIndex(self.step)
        running, last = self.test == "run", self.step == len(STEPS) - 1
        self.more.setVisible(self.ready and self.step == 1)
        allow(self.more, not self.at_work, AT_WORK)
        self.skip.setVisible(last and not self.ready)
        self.back.setVisible(self.step > 2 * self.saved and not self.ready)
        self.cancel.setVisible(not self.ready)
        self.cancel.setText("Close" if self.saved else "Cancel")
        for control in (self.skip, self.back):
            allow(control, not running, "Wait for the answer to the test.")
        self._show_go(running, last)

    def _go_text(self, last: bool) -> str:
        if self.ready:
            return "Finish"
        if not last:
            return "Next"
        if self.test == "bad":
            return "Send it again"
        return "Send the test"

    def _show_go(self, running: bool, last: bool) -> None:
        self.going.show(running, self._go_text(last))
        found = self.report.get("input") == "found"
        waits = self.step > 0 and not found and not self.ready
        at_work = self.at_work and not self.ready
        why = (
            "This goes on once the message box is there."
            if waits
            else "Wait for the answer to the test."
            if running
            else AT_WORK
        )
        allow(self.go, not (running or waits or at_work), why)

    def _go_back(self) -> None:
        self.step -= 1
        self.test, self.seen = "", 0
        self._show_step()

    def _go_on(self) -> None:
        self.problem.hide()
        if self.ready:
            self.reject()
        elif self.step == 0:
            self._begin()
        elif self.step == len(STEPS) - 1:
            self._send_test()
        else:
            self.step += 1
            self._tell_test()
            self._show_step()

    def _begin(self) -> None:
        try:
            choice = self.form.read()
            page = self.host.begin_agent(choice, self.page)
        except (SiteError, ValueError, OSError) as e:
            self.show_problem(str(e))
            return
        self.lead, self.copy = choice.lead, choice.own_copy
        if choice.new_site:
            self.form.add(choice.site)
        self.setWindowTitle(f"New website agent: {choice.name}")
        if page is not self.page:
            self._change_page(page)
        if choice.site.open_in == "copy":
            self.step = len(STEPS) - 1  # there is no page to check
            self._finish()
        else:
            self.step, self.seen = 1, 0
            self.careful = self.form.careful.isChecked()
            self.patience.start()
            self._show_step()

    def _change_page(self, page) -> None:
        old, self.report = self.page, {}
        self.blank.hide()
        if old:
            self.release()
            self.host.close_chat(old)
        self.hold(page)
        self.host.use_page(page)
        self.show_report({})

    def _trust(self) -> None:
        """Go on by itself once the message box is there to stay."""
        found = self.report.get("input") == "found"
        self.seen = self.seen + 1 if found else 0
        if self.step != 1 or self.careful or self.ready or self.leaving:
            return
        if self.seen >= SURE and not self.host.pick_words:
            self._finish()

    # --- the end ------------------------------------------------------------

    def _finish(self) -> None:
        self.test = "ok"
        self.saved = True
        self.patience.stop()
        name = self.page.agent.name
        try:
            self.host.keep_agent(self.page)
            self.host.begin_under(name, self.lead)
            self.host.begin_copy(name, self.copy)
        except OSError as e:
            self.show_problem(f"{name} is ready, but could not be saved: {e}")
        words = self.trial.words if self.step > 1 else self.site.words
        words.setText(
            f"✓ {name} is ready. Write to it in the Assistant panel at any "
            "time.\n\nPress Finish to close this window. The page keeps "
            "working in the background."
        )
        self._show_step()

    # --- what the window hears ----------------------------------------------

    def show_problem(self, text: str) -> None:
        self.problem.setText(f"✕ {text}")
        self.problem.show()

    def show_report(self, report: dict) -> None:
        """What is known of the page now."""
        if report.get("loading"):
            return
        self.report = {} if report.get("closed") else report
        self.parts.show_report(self.report)
        if not self.ready:
            self.site.show_report(self.report)
            self._trust()
        self._show_step()

    def show_picking(self, part: str) -> None:
        self.parts.show_picking(part)
        self.site.pick.setText(
            "Cancel" if part == "input" else "Pick the message box"
        )

    def refresh(self) -> None:
        super().refresh()
        self._show_step()
        if self.leaving and self.page and not self.page.conversation.busy:
            self.reject()

    def dismiss(self) -> None:
        self.host.setup = None
        super().dismiss()

    def reject(self) -> None:
        """Close. What is not ready yet goes away with its page."""
        page = self.page
        if page and self.test == "run" and page.conversation.busy:
            self.leaving = True
            self.hide()
            self.host.backend.stop(page.driver)
            return
        self.host.setup = None
        super().reject()
        if page and not self.saved:
            self.host.close_chat(page)
