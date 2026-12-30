"""Assistant turns, file updates, undo and clipboard handoff."""

from __future__ import annotations

import re

from PySide6.QtGui import QGuiApplication

from .assistant import ChangesCard
from .backend import Approval
from .editor_io import Source
from .tools import Change


class TurnMixin:
    """Coordinate the active assistant turn with the editor and backend."""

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
        self._working(
            True
        )  # at once, so the tab cannot be changed before the turn starts
        self.backend.send(text, self.assistant.take_parts())

    def _unsent(self, text: str, parts: list) -> None:
        """Give a request back that did not reach the website."""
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
            self._working(True)
            self.backend.read_again()

    def _working(self, busy: bool) -> None:
        self._busy = busy
        self.assistant.set_busy(busy)
        self.git.update_actions()
        if not busy and self.git.active:
            self.git.refresh()
        editor, browser = self.editor, self.browser
        for widget in (
            editor.projects,
            editor.browse,
            browser.sites,
            browser.add,
            browser.place,
            browser.retry,
            self.settings,
        ):
            widget.setEnabled(not busy)
        self.tabs.lock(
            p for p in browser.pages() if busy and p is not self._chat
        )
        self._replacements.clear()
        self.editor.refresh_files_async()
        if busy:
            self._say("Waiting for the AI")
        else:
            self._check()

    def _did(self, text: str, result: str, ok: bool) -> None:
        self.assistant.add_did(text, result, ok)
        self.editor.refresh_files_async()

    def _asked(self, approval: Approval) -> None:
        self.assistant.show()
        summary = ""
        if approval.change:
            view = self.editor.show_diff(*approval.change)
            summary = (
                f"{view.added} added, {view.removed} removed. Shown in the "
                f"editor."
            )
        self.assistant.show_approval(approval, summary)
        self._say("Waiting for your approval")

    def _answered(self) -> None:
        self.editor.close_diff()
        self.assistant.close_approval()
        self._say("Waiting for the AI")

    def _files_changed(self, changes: list[Change]) -> None:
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
        self.assistant.add_changes(changes)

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
        self.backend.switched([c for c in changes if c in done])

    def _confirm_switch(self, changes, verb):
        newer = ", ".join(c.name for c in changes if self._newer(c))
        return not newer or self.editor.confirm(
            f"{newer} changed again after this. {verb} anyway and lose "
            f"what is newer?",
            f"{verb} anyway",
        )

    def _press_send(self, wanted: bool, name: str) -> None:
        self.assistant.show_press_send(wanted, name)
        if wanted:
            self.show_chat()
            what = f'"{name}"' if name else "send"
            self._say(f"Waiting for you to press {what} on the page")
        else:
            self._say("Waiting for the AI")

    # --- copy and paste -----------------------------------------------------

    def _copy(self, text: str) -> None:
        self._copied = text
        QGuiApplication.clipboard().setText(text)

    def _want_copied(self, wanted: bool) -> None:
        self.assistant.show_copied(wanted)
        changed = QGuiApplication.clipboard().dataChanged
        if wanted:
            self._say("Waiting for you to copy the AI's reply")
            changed.connect(self._clipboard_changed)
        else:
            changed.disconnect(self._clipboard_changed)

    def _clipboard_changed(self) -> None:
        # A finished tool call can only be the reply. Anything else waits for
        # the button.
        text = QGuiApplication.clipboard().text()
        if "@@tool" in text and re.search(r"(?m)^\W*@@end", text):
            self._use_copied(False)

    def _use_copied(self, asked: bool) -> None:
        text = QGuiApplication.clipboard().text()
        own, found = ("".join(t.split()) for t in (self._copied, text))
        if found and not (own and own[:200] in found):
            self.backend.use_copied(text)
        elif asked:
            self.assistant.add_problem(
                "Copy the AI's reply on the website first.", False
            )
