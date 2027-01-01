"""Assistant prompts for approvals, manual sending and clipboard replies."""

from __future__ import annotations

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QPlainTextEdit

from .backend import Approval
from .conversation import LEAD, Conversation, TextBlock
from .theme import S, button, code_font, label, row
from .ui import clean


class PromptsMixin:
    """Keep action cards attached to the conversation awaiting input.

    Each method is about the conversation in front unless told otherwise.
    """

    def show_approval(
        self,
        approval: Approval,
        summary: str,
        to: Conversation | None = None,
    ) -> None:
        to = to or self.conversation
        to.put_card(LEAD, None)
        if approval.decider:
            self._show_lead(approval, to)
            return
        to.approval = approval
        items = self._approval_items(approval, summary)
        allow = button("Allow", lambda: self.allow.emit(approval), primary=True)
        refuse = button("Decline", lambda: self.decline.emit(approval, ""))
        items.append(row(allow, refuse, None))
        if approval.can_always:
            what = "all edits" if approval.change else "this tool"
            items.append(
                button(
                    f"Allow {what} this session",
                    lambda: self.always.emit(approval),
                )
            )
        card = self._boxed("card", *items)
        card.action = allow
        to.put_card("approval", card)
        self._refresh()

    def _show_lead(self, approval: Approval, to: Conversation) -> None:
        """A request that another agent decides, unless the user does."""
        to.approval = None
        to.put_card("approval", None)
        words = label(f"◐ {approval.decider} decides this, as its lead.")
        words.setWordWrap(True)
        mine = button(
            "Decide it myself", lambda: self.take_over.emit(approval.id)
        )
        items = self._approval_items(approval, "")
        card = self._boxed("card", *items, words, row(mine, None))
        card.action, card.decider = mine, approval.decider
        to.put_card(LEAD, card)
        self._refresh()

    def _approval_items(self, approval, summary):
        title = TextBlock(approval.title)
        font = title.font()
        font.setWeight(QFont.Weight.DemiBold)
        title.setFont(font)
        items: list = [title]
        if approval.note:
            items.append(label(f"{approval.note}.", dim=True))
            items[-1].setWordWrap(True)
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

    def close_approval(self, to: Conversation | None = None) -> None:
        to = to or self.conversation
        to.approval = None
        to.put_card("approval", None)
        to.put_card(LEAD, None)
        self._refresh()

    def show_press_send(
        self, wanted: bool, name: str = "", to: Conversation | None = None
    ) -> None:
        """Ask the user to press send on the page, or the button for the rest of
        an answer."""
        card = None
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
            card = self._boxed("card", title, text)
        (to or self.conversation).put_card("send", card)

    def show_copied(self, wanted: bool, to: Conversation | None = None) -> None:
        card = None
        if wanted:
            text = label(
                "Paste it into the AI's chat and send it. When the AI has "
                "finished, copy its "
                "whole reply with the website's copy button.",
                dim=True,
            )
            text.setWordWrap(True)
            use = button(
                "Use the copied reply", self.use_copied.emit, primary=True
            )
            again = button("Copy message again", self.copy_again.emit)
            title = label("Message copied", strong=True)
            card = self._boxed(
                "card", title, text, row(use, None), row(again, None)
            )
            card.action = use
        (to or self.conversation).put_card("copy", card)
