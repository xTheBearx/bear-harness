"""Assistant prompts for approvals, manual sending and clipboard replies."""

from __future__ import annotations

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QPlainTextEdit

from .backend import Approval
from .conversation import TextBlock
from .theme import S, button, code_font, label, row
from .ui import clean


class PromptsMixin:
    """Keep action cards attached to the conversation awaiting input."""

    def show_approval(self, approval: Approval, summary: str) -> None:
        self.close_approval()
        self.approval = approval
        items = self._approval_items(approval, summary)
        self.allow_button = button(
            "Allow", lambda: self.allow.emit(approval), primary=True
        )
        refuse = button("Decline", lambda: self.decline.emit(approval, ""))
        items.append(row(self.allow_button, refuse, None))
        if approval.can_always:
            what = "all edits" if approval.change else "this tool"
            items.append(
                button(
                    f"Allow {what} this session",
                    lambda: self.always.emit(approval),
                )
            )
        self._card = self._add(self._boxed("card", *items))
        self._refresh()

    def _approval_items(self, approval, summary):
        title = TextBlock(approval.title)
        font = title.font()
        font.setWeight(QFont.Weight.DemiBold)
        title.setFont(font)
        items: list = [title]
        if summary:
            items.append(label(summary, dim=True))
            items[-1].setWordWrap(True)
        if approval.detail:
            detail = QPlainTextEdit(clean(approval.detail), objectName="detail")
            detail.setReadOnly(True)
            detail.setAccessibleName("Approval details")
            detail.setTabChangesFocus(True)
            detail.setFont(code_font())
            lines = min(12, approval.detail.count("\n") + 2)
            detail.setFixedHeight(
                lines * detail.fontMetrics().height() + 2 * S["gap-group"]
            )
            items.append(detail)
        return items

    def close_approval(self) -> None:
        self.approval = None
        if self._card:
            self._card.deleteLater()
            self._card = None
        self._refresh()

    def show_press_send(self, wanted: bool, name: str = "") -> None:
        """Ask the user to press send on the page, or the button for the rest of
        an answer."""
        if self._send_card:
            self._send_card.deleteLater()
            self._send_card = None
        if wanted:
            title = (
                "The answer was cut off"
                if name
                else "Message ready in the browser"
            )
            text = label(
                f'Press "{clean(name)}" on the website for the rest. To '
                f"use the answer as it is, "
                'press Stop and then "Read latest reply".'
                if name
                else "Press the website's send button to continue.",
                dim=True,
            )
            text.setWordWrap(True)
            title = label(title, strong=True)
            self._send_card = self._add(self._boxed("card", title, text))

    def show_copied(self, wanted: bool) -> None:
        if self._copy_card:
            self._copy_card.deleteLater()
            self._copy_card = None
        if wanted:
            text = label(
                "Paste it into the AI's chat and send it. When the AI has "
                "finished, copy its "
                "whole reply with the website's copy button.",
                dim=True,
            )
            text.setWordWrap(True)
            self.use_button = button(
                "Use the copied reply", self.use_copied.emit, primary=True
            )
            again = button("Copy message again", self.copy_again.emit)
            title = label("Message copied", strong=True)
            self._copy_card = self._add(
                self._boxed(
                    "card",
                    title,
                    text,
                    row(self.use_button, None),
                    row(again, None),
                )
            )
