"""Show which chats are at work and which of them wait for the user.

Several chats can work at the same time. One is in front: it has the Assistant
panel, and its proposed change is in the editor.
"""

from __future__ import annotations

from PySide6.QtGui import QGuiApplication

from .assistant import Conversation
from .driver import Driver


class ChatsMixin:
    """Keep the view in step with the chats."""

    @property
    def _busy(self) -> bool:
        """Whether the chat in front is at work."""
        return bool(self._chat and self._chat.conversation.busy)

    @property
    def agents_busy(self) -> bool:
        return bool(self._busy_pages())

    def _busy_pages(self) -> list:
        pages = self.browser.pages()
        return [p for p in pages if p.conversation and p.conversation.busy]

    def _talk(self, driver: Driver | None) -> Conversation | None:
        """The conversation of a chat, or None if its tab is gone."""
        if driver is None:
            return self._chat.conversation if self._chat else None
        pages = self.browser.pages()
        return next((p.conversation for p in pages if p.driver is driver), None)

    def _in_front(self, driver: Driver | None) -> bool:
        return bool(self._chat) and driver in (None, self._chat.driver)

    def _show_work(self) -> None:
        """Mark the tabs and lock what a chat at work still needs."""
        busy, here = self._busy_pages(), self._chat
        same_site = any(p.site_name == here.site_name for p in busy)
        editor, browser = self.editor, self.browser
        for widget, free in (
            (editor.projects, not busy),
            (editor.browse, not busy),
            (self.settings, not busy),
            (browser.sites, here not in busy),
            (self.assistant.reset, here not in busy or not browser.away),
            (browser.place, not same_site),
            (browser.retry, not same_site),
        ):
            widget.setEnabled(free)
        self.assistant.reset.setToolTip(
            "Start a new chat"
            if self.assistant.reset.isEnabled()
            else "Wait for a reply or press Stop."
        )
        self._mark_tabs(busy)
        browser.keep_running(busy)
        self._show_waiting()
        self.commands.refresh()

    def _mark_tabs(self, busy: list) -> None:
        for page in self.browser.pages():
            self.tabs.mark(page, page.conversation.sign)
        self.tabs.keep_open(busy)

    def _show_waiting(self) -> None:
        """Say that other chats need the user."""
        count = len(self._waiting_pages())
        self.waiting.setVisible(bool(count))
        self.waiting.setText(
            f"⚠ {count} chats wait for you"
            if count > 1
            else "⚠ 1 chat waits for you"
        )

    def _waiting_pages(self) -> list:
        return [
            p
            for p in self.browser.pages()
            if p is not self._chat and p.conversation and p.conversation.waits
        ]

    def go_to_waiting(self) -> None:
        """Open the chat that needs the user, and the change it asks about."""
        if not (pages := self._waiting_pages()):
            return
        self.tabs.choose(pages[0])
        self.assistant.show()
        if self.editor.diff:
            self.tabs.choose(self.editor.diff)

    def _say_turn(self) -> None:
        """Say what the turn in front waits for."""
        talk = self._chat.conversation
        cards = talk.cards
        self._say(
            "Waiting for your approval"
            if "approval" in cards
            else "Waiting for you to press send on the page"
            if "send" in cards
            else "Waiting for you to copy the AI's reply"
            if "copy" in cards
            else talk.hint or "Waiting for the AI"
        )

    def _resume_view(self) -> None:
        """Show what the chat that has just come to the front waits for."""
        talk = self._chat.conversation
        talk.news = ""
        self._take_back()
        if talk.approval:
            self._present(talk.approval, front=False)
        if talk.copied and "copy" in talk.cards:
            QGuiApplication.clipboard().setText(talk.copied)
        self._show_work()
        if talk.busy:
            self._say_turn()
