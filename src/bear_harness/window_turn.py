"""Turns of the chats, file updates, undo and clipboard handoff.

What the backend says of a chat ends with its driver. Only the chat in front may
change the view or the status.
"""

from __future__ import annotations

import re

from PySide6.QtGui import QGuiApplication

from .assistant import ChangesCard
from .backend import Approval
from .driver import Driver
from .editor_io import Source
from .tools import Change


class TurnMixin:
    """Coordinate the turns with the editor and backend."""

    def send(self, text: str) -> None:
        if self.git.writing or self.git.conflict.dirty():
            self._say(
                "Finish the Git operation or stage your edited result first.",
                "warn",
            )
            return
        if not self.editor.settle_unsaved(
            "The AI works on the files as they are on disk."
        ):
            return
        self.assistant.ask.clear()
        self.assistant.add_you(text)
        driver = self._chat.driver
        # At once, so the tab cannot be closed before the turn starts.
        self._working(True, driver)
        self.backend.send(text, self.assistant.take_parts(), driver)

    def stop(self) -> None:
        self.backend.stop(self._chat.driver)

    def _unsent(self, text: str, parts: list, driver=None) -> None:
        """Give a request back that did not reach the website."""
        if talk := self._talk(driver):
            talk.returned = (text, parts)
            self._take_back()

    def _take_back(self) -> None:
        talk = self._chat.conversation
        if not talk.returned:
            return
        (text, parts), talk.returned = talk.returned, None
        if not self.assistant.ask.toPlainText():
            self.assistant.ask.setPlainText(text)
        for part in parts:
            self.assistant.add_part(part)

    def _read_again(self) -> None:
        if (
            not self._busy
            and not self.git.writing
            and not self.git.conflict.dirty()
        ):
            self._working(True, self._chat.driver)
            self.backend.read_again(self._chat.driver)

    def _working(self, busy: bool, driver: Driver | None = None) -> None:
        if not (talk := self._talk(driver)):
            return
        self.assistant.set_busy(busy, talk)
        talk.hint = ""
        if busy:
            talk.news = ""
        elif not self._in_front(driver):
            talk.news = talk.news or "✓"
        self.git.update_actions()
        if not busy and self.git.active:
            self.git.refresh()
        if not self.agents_busy:
            self._replacements.clear()
        self._show_work()
        self.editor.refresh_files_async()
        if self._in_front(driver):
            self._say_turn() if busy else self._check()

    def _said(self, text: str, driver: Driver | None = None) -> None:
        if talk := self._talk(driver):
            talk.said = text
            self.assistant.add_said(text, talk)

    def _failed(self, text: str, can_read: bool, driver=None) -> None:
        if talk := self._talk(driver):
            self.assistant.add_problem(text, can_read, talk)
            if not self._in_front(driver):
                talk.news = "✕"
                self._show_work()

    def _hinted(self, text: str, driver: Driver | None = None) -> None:
        if (talk := self._talk(driver)) and talk.busy:
            talk.hint = text
            self._show_work()
        if self._picking:
            self.say_pick(text)
        elif self._in_front(driver):
            self._say(text)

    def _did(self, text: str, result: str, ok: bool, driver=None) -> None:
        if talk := self._talk(driver):
            self.assistant.add_did(text, result, ok, talk)
        self.editor.refresh_files_async()

    def _asked(self, approval: Approval, driver: Driver | None = None) -> None:
        if approval.decider:
            self._lead_asked(approval, driver)
        elif self._in_front(driver):
            self.assistant.show()
            self._present(approval)
            self._say_turn()
        elif talk := self._talk(driver):
            self.assistant.show_approval(approval, "", talk)
        self._show_work()

    def _lead_asked(self, approval: Approval, driver: Driver | None) -> None:
        """A lead decides this, so the user is not asked."""
        path = approval.change[0] if approval.change else None
        editor = self.editor.editor_for(path) if path else None
        if editor and editor.dirty:  # only the user can give that up
            desk = self.backend.post.desk
            why = "You have unsaved changes in this file"
            self.backend.post.ask(desk.take_over, approval.id, why)
        if self._in_front(driver):
            self.editor.close_diff()
        if talk := self._talk(driver):
            self.assistant.show_approval(approval, "", talk)

    def _present(self, approval: Approval, front: bool = True) -> None:
        """Ask in the chat in front, beside the proposed text."""
        summary = ""
        if approval.change:
            view = self.editor.show_diff(*approval.change, front=front)
            summary = (
                f"{view.added} added, {view.removed} removed. Shown in the "
                f"editor."
            )
        self.assistant.show_approval(approval, summary)

    def _answered(self, driver: Driver | None = None) -> None:
        if self._in_front(driver):
            self.editor.close_diff()
        if talk := self._talk(driver):
            self.assistant.close_approval(talk)
            self._show_work()
        if self._in_front(driver):
            self._say_turn()

    def _files_changed(self, changes: list[Change], driver=None) -> None:
        for change in changes:
            if not (pending := self._replacements.pop(change.path, None)):
                continue
            editor, revision = pending
            if (
                self.editor.editor_for(change.path) is editor
                and editor.document().revision() == revision
                and not editor.saving
                and change.after is not None
            ):
                try:
                    editor.load(Source.from_bytes(change.after))
                except OSError as exc:
                    self.editor.warn(str(exc))
        if talk := self._talk(driver):
            card = self.assistant.add_changes(changes, talk)
            self.say_where(card, driver)

    def _allow(self, approval: Approval) -> None:
        if self._may_replace(approval):
            self.backend.answer(approval.id, None)

    def _always(self, approval: Approval) -> None:
        if self._may_replace(approval):
            self.backend.always_allow(approval)

    def _decline(self, approval: Approval, reason: str) -> None:
        text = (
            f"The user declined this and said: {reason}"
            if reason
            else "The user declined this."
        )
        self.backend.answer(approval.id, text)

    def _newer(self, change: Change) -> bool:
        """Whether a file has work in it from after this change."""
        editor = self.editor.editor_for(change.path)
        return not change.expected() or bool(editor and editor.dirty)

    def _undo(self, card: ChangesCard, changes: list[Change]) -> None:
        """Undo what the AI did to some files, or do it again."""
        if self.editor.saving:
            self._say("Wait for the files to finish saving.")
            return
        redo, done = changes[0].undone, []
        verb = "Redo" if redo else "Undo"
        try:
            if not self._confirm_switch(changes, verb):
                return
            # Backwards, so that a folder made for new files is empty when the
            # first one goes.
            for change in changes if redo else reversed(changes):
                change.switch()
                done.append(change)
                self.editor.show_disk(change.path)
        except OSError as e:
            self.editor.warn(str(e))
        card.refresh()
        self.backend.switched(
            [c for c in changes if c in done], self._chat.driver
        )

    def _confirm_switch(self, changes, verb):
        newer = ", ".join(c.name for c in changes if self._newer(c))
        return not newer or self.editor.confirm(
            f"{newer} changed again after this. {verb} anyway and lose "
            f"what is newer?",
            f"{verb} anyway",
        )

    def _press_send(self, wanted: bool, name: str, driver=None) -> None:
        if not (talk := self._talk(driver)):
            return
        talk.hint = ""
        self.assistant.show_press_send(wanted, name, talk)
        self._show_work()
        if not self._in_front(driver):
            return
        if wanted:
            self._show_to_press(self._chat)
            what = f'"{name}"' if name else "send"
            self._say(f"Waiting for you to press {what} on the page")
        else:
            self._say_turn()

    def _show_to_press(self, page) -> None:
        """Show the page whose send button is wanted. In the Agents view it
        gets a window that goes away once the button is pressed."""
        if self.browser.lent(page):
            return
        if self.tabs.page() is not self.agents:
            self.show_chat()
        elif self.browser.web:
            self.show_page(page, passing=True)

    # --- copy and paste -----------------------------------------------------

    def _copy(self, text: str, driver: Driver | None = None) -> None:
        """Hand a message to the user. One of a chat that is not in front waits
        until it is, and leaves the clipboard alone."""
        if talk := self._talk(driver):
            talk.copied = text
        if self._in_front(driver):
            QGuiApplication.clipboard().setText(text)

    def _want_copied(self, wanted: bool, driver: Driver | None = None) -> None:
        if not (talk := self._talk(driver)):
            return
        self.assistant.show_copied(wanted, talk)
        self._show_work()
        if wanted and self._in_front(driver):
            self._say_turn()

    def _clipboard_changed(self) -> None:
        # A finished tool call can only be the reply. Anything else waits for
        # the button.
        if self._closing or not self._chat:
            return
        if "copy" not in self._chat.conversation.cards:
            return
        text = QGuiApplication.clipboard().text()
        if "@@tool" in text and re.search(r"(?m)^\W*@@end", text):
            self._use_copied(False)

    def _use_copied(self, asked: bool) -> None:
        text = QGuiApplication.clipboard().text()
        own = self._chat.conversation.copied
        own, found = ("".join(t.split()) for t in (own, text))
        if found and not (own and own[:200] in found):
            self.backend.use_copied(text, self._chat.driver)
        elif asked:
            self.assistant.add_problem(
                "Copy the AI's reply on the website first.", False
            )
