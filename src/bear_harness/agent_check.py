"""A closer look at a website: which parts were found, and a test message."""

from __future__ import annotations

from .theme import refresh_state
from .ui import clean


class CloserLook:
    """The last two steps of the setup window, which are left out when the
    message box is found at once."""

    def _look_closer(self) -> None:
        """Check the page and test it, after the message box was not found or
        because the user wants to."""
        self.timer.stop()
        self.careful, self.test, self.step = True, "", 2
        self._show_step()

    def picked(self, part: str) -> None:
        """The user showed a part. If it was the message box, the rest of the
        page may be unusual too."""
        if part == "input" and self.step == 1:
            self._look_closer()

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
