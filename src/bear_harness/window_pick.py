"""Pick a part on the page, and go on with what needed it."""

from __future__ import annotations

from .browser_pane import AwayTab
from .chat import LABELS
from .driver import Driver

WHAT = {
    "input": "message box",
    "send": "send button",
    "reply": "latest reply",
}


class PickMixin:
    """What the user shows on a page, and what follows from it."""

    def _start_picks(self) -> None:
        self._mending = None  # a page, the part it lacks and the problem
        self._opened = False  # whether its window is there only for the pick
        self.pick_words = ""  # what to click now
        self.backend.picking.connect(self._picking_changed)
        self.backend.picked.connect(self._picked)
        self.backend.missing.connect(self._missing)
        self.assistant.mend.connect(self.mend)

    def _pick(self, part: str) -> None:
        if self._picking:
            self.backend.cancel_pick()
        else:
            self.backend.pick(part)

    def _picking_changed(self, part: str) -> None:
        self._picking = part
        self.browser.show_picking(part)
        if self.setup:
            self.setup.show_picking(part)
        if part:
            self.say_pick(
                f"Click the {WHAT[part]} on the page. The click is caught, so "
                "nothing is sent"
            )
        else:
            self.say_pick("")
            self._check()

    def say_pick(self, text: str) -> None:
        """Say what to click, also in a window that covers the status bar."""
        self.pick_words = text
        if text:
            self._say(text)
        for window in list(self.page_windows.values()):
            window.refresh()

    # --- a part that a request needed -----------------------------------------

    def _missing(self, part: str, text: str, driver: Driver) -> None:
        if talk := self._talk(driver):
            self.assistant.add_missing(part, text, talk)
            if not self._in_front(driver):
                talk.news = "✕"
                self._show_work()

    def mend(self, part: str, problem: str) -> None:
        """Let the user show the part, in front of any view."""
        if self._busy or self._picking:
            return
        page = self._chat
        self._mending = (page, part, problem)
        self._opened = page not in self.page_windows
        if not isinstance(page, AwayTab):
            self.show_page(page)
        self.backend.pick(part)

    def _picked(self, part: str, driver: Driver) -> None:
        setup = self.setup
        if part and setup and setup.page and setup.page.driver is driver:
            setup.picked(part)
        mending, self._mending = self._mending, None
        page = self._chat
        if not mending or mending[:2] != (page, part):
            return
        if self._opened:
            self._take_page_back(page)
        self._say(f"{LABELS[part]} found.")
        self._go_on(part, mending[2])

    def _go_on(self, part: str, problem: str) -> None:
        """Do what stopped because of the part. It is never done twice, as
        without the message box or the send button nothing was sent."""
        name = self._chat.agent.name
        if part == "reply":
            self._read_again()
        elif text := self.assistant.ask.toPlainText().strip():
            self.send(text)
        elif failed := [
            m.id
            for m in self.mail.values()
            if m.receiver == name
            and m.state == "failed"
            and m.why == problem
            and m.kind != "request"
        ]:
            self.let_go(failed)
