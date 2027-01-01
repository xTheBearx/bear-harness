"""Set up a website agent: choose the site, sign in, check it, test it.

Once the test has passed, the window closes to the background by itself.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .agent_steps import PartsForm, SignInForm, TrialForm, WebsiteForm
from .page_window import PageWindow
from .sites import SiteError
from .theme import (
    M,
    S,
    button,
    elided,
    label,
    panel,
    refresh_state,
    row,
    wrapped,
)
from .ui import clean

STEPS = ("Website", "Sign in", "Check the page", "Test message")


class SetupWindow(PageWindow):
    """Four steps at the left, the page of the agent at the right."""

    def __init__(self, host, first: str) -> None:
        self.step = 0
        self.test = ""  # "run", "ok" or "bad"
        self.leaving = False
        self.report: dict = {}
        self.first = first
        super().__init__(host, None, "New website agent")
        self.timer = QTimer(self, singleShot=True, interval=2 * M["outcome-ms"])
        self.timer.timeout.connect(self.reject)
        self.keep.toggled.connect(self._keep_open)
        self.site.picked.connect(host.pick_part)
        self.parts.picked.connect(host.pick_part)
        self._show_step()
        self.form.name.setFocus()

    # --- layout -------------------------------------------------------------

    def _fill(self) -> None:
        self.state = elided()
        self.blank = wrapped("The website opens here in the next step.")
        self.blank.setAlignment(Qt.AlignmentFlag.AlignCenter)
        right = QWidget(objectName="centre")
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
        self.signs = [label() for _ in STEPS]
        for sign in self.signs:
            column.addWidget(sign)
        self.form = WebsiteForm(self.first)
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
        self.keep = QCheckBox("Keep this window open")
        self.keep.setToolTip("Do not close it after the test")
        self.skip = button("Skip the test", self._finish)
        self.skip.setToolTip("Use this agent without trying it first")
        self.back = button("Back", self._go_back)
        self.go = button("Next", self._go_on, primary=True)
        self.go.setDefault(True)
        self.cancel = button("Cancel", self.reject)
        self.cancel.setToolTip(
            "Close the page again (Esc). A new website stays in your list"
        )
        self.add_buttons(
            self.keep, None, self.skip, self.back, self.go, self.cancel
        )

    # --- steps --------------------------------------------------------------

    @property
    def ready(self) -> bool:
        """Whether the agent is set up."""
        return self.test == "ok"

    def _show_step(self) -> None:
        for index, (sign, title) in enumerate(
            zip(self.signs, STEPS, strict=True)
        ):
            done = index < self.step or self.ready
            mark = "✓" if done else "▸" if index == self.step else "·"
            sign.setText(f"{mark}  {title}")
            sign.setProperty("strong", index == self.step)
            sign.setProperty("dim", index > self.step and not done)
            refresh_state(sign, "pass" if done else "")
            sign.style().polish(sign)
        self.forms.setCurrentIndex(self.step)
        running, last = self.test == "run", self.step == len(STEPS) - 1
        self.keep.setVisible(last)
        self.skip.setVisible(last and not self.ready)
        self.back.setVisible(self.step > 0 and not self.ready)
        self.cancel.setVisible(not self.ready)
        for control in (self.skip, self.back):
            control.setEnabled(not running)
        self._show_go(running, last)

    def _show_go(self, running: bool, last: bool) -> None:
        text = "Next"
        if self.ready:
            text = "Close to background"
        elif last:
            text = "◐ Waiting…" if running else "Send the test"
            if self.test == "bad":
                text = "Send it again"
        self.go.setText(text)
        refresh_state(self.go, "busy" if running else "")
        found = self.report.get("input") == "found"
        waits = self.step > 0 and not found and not self.ready
        self.go.setEnabled(not running and not waits)
        self.go.setToolTip("Sign in on the page first." if waits else "")

    def _go_back(self) -> None:
        self.step -= 1
        self.test = ""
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
        if choice.new_site:
            self.form.add(choice.site)
        self.setWindowTitle(f"New website agent: {choice.name}")
        if page is not self.page:
            self._change_page(page)
        if choice.site.open_in == "copy":
            self.step = len(STEPS) - 1  # there is no page to check
            self._finish()
        else:
            self.step = 1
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

    # --- test ---------------------------------------------------------------

    def _tell_test(self) -> None:
        sender = self.page.agent and self.host.site_of(self.page).submit
        self.trial.words.setText(
            "Bear Harness writes “Reply with the word ready.” on the page and "
            "reads the answer."
            + (" You press send there." if sender == "manual" else "")
        )
        self.trial.result.setText("")

    def _send_test(self) -> None:
        self.test = "run"
        self.trial.result.setText("◐ Waiting for the answer…")
        refresh_state(self.trial.result, "")
        self._show_step()
        self.host.test_agent(self.page)

    def tested(self, text: str, ok: bool) -> None:
        """The test is over: what the AI answered, or what went wrong."""
        if self.leaving or self.test != "run":
            return
        short = clean(text).strip()[:200]
        if ok and short:
            self.trial.result.setText(f"✓ The answer was read: “{short}”")
            refresh_state(self.trial.result, "pass")
            self._finish()
            return
        self.test = "bad"
        self.trial.result.setText(f"✕ {short or 'The answer was empty.'}")
        refresh_state(self.trial.result, "fail")
        self._show_step()

    def _finish(self) -> None:
        self.test = "ok"
        name = self.page.agent.name
        try:
            self.host.keep_agent(self.page)
        except OSError as e:
            self.show_problem(f"{name} works, but could not be saved: {e}")
            self.keep.setChecked(True)
        self._keep_open(self.keep.isChecked())
        self._show_step()

    def _keep_open(self, keep: bool) -> None:
        if not self.ready:
            return
        name = self.page.agent.name
        self.trial.words.setText(
            f"{name} is ready. "
            + (
                "This window stays open until you close it."
                if keep
                else "This window closes to the background now. The page "
                "keeps working there."
            )
        )
        self.timer.stop() if keep else self.timer.start()

    # --- what the window hears ----------------------------------------------

    def show_problem(self, text: str) -> None:
        self.problem.setText(f"✕ {text}")
        self.problem.show()

    def show_report(self, report: dict) -> None:
        """What is known of the page now."""
        if report.get("loading"):
            return
        self.report = {} if report.get("closed") else report
        self.site.show_report(self.report)
        self.parts.show_report(self.report)
        self._show_step()

    def show_picking(self, part: str) -> None:
        self.parts.show_picking(part)
        self.site.pick.setText(
            "Cancel" if part == "input" else "Pick the message box"
        )

    def refresh(self) -> None:
        super().refresh()
        if self.leaving and self.page and not self.page.conversation.busy:
            self.reject()

    def dismiss(self) -> None:
        self.host.setup = None
        super().dismiss()

    def reject(self) -> None:
        """Close. What is not ready yet goes away with its page."""
        page = self.page
        if page and not self.ready and page.conversation.busy:
            self.leaving = True
            self.hide()
            self.host.backend.stop(page.driver)
            return
        self.host.setup = None
        super().reject()
        if page and not self.ready:
            self.host.close_chat(page)
