"""Assistant panel, attachment list and request state."""

from __future__ import annotations

import html

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .agent_about import AboutAgent
from .assistant_prompts import PromptsMixin
from .attach import Part
from .backend import Approval
from .chat_controls import LABELS
from .conversation import AskBox as AskBox
from .conversation import ChangesCard as ChangesCard
from .conversation import Conversation as Conversation
from .conversation import TextBlock as TextBlock
from .theme import (
    Options,
    S,
    button,
    close_button,
    elided,
    label,
    panel,
    row,
)
from .tools import Change
from .ui import clean
from .work_button import WorkButton


class AssistantPanel(PromptsMixin, QFrame):
    send = Signal(str)
    stop = Signal()
    new_chat = Signal()
    read_again = Signal()
    mend = Signal(str, str)  # a part to pick, and the problem without it
    allow = Signal(object)
    always = Signal(object)
    decline = Signal(object, str)
    take_over = Signal(int)  # the id of an Approval that a lead has
    use_copied = Signal()
    copy_again = Signal()
    switch = Signal(
        object, object
    )  # a ChangesCard, and which of its changes to undo or redo

    def __init__(self) -> None:
        super().__init__(objectName="assistant")
        self._problem = ""
        self.parts: list[Part] = []  # what goes along with the next request

        self.conversations = QStackedWidget()

        self.reset = button("New chat", self.new_chat.emit)
        self.reset.setToolTip("Start a new chat")
        self.notice = label(dim=True)
        self.notice.setWordWrap(True)
        self.ask = AskBox(objectName="ask")
        self.ask.setFixedHeight(3 * S["list-row"])
        self.ask.submitted.connect(self._submit)
        self._attachment_area()
        self.servers = elided("MCP not connected", dim=True)
        self.stop_button = button("Stop", self.stop.emit)
        self.sending = WorkButton(
            "Send", self._submit, "Waiting…", primary=True
        )
        self.send_button = self.sending.press
        for control in (self.reset, self.stop_button, self.send_button):
            control.setSizePolicy(
                QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
            )

        self._layout()
        self._refresh()

    def _layout(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(*([S["gap-group"]] * 4))
        layout.setSpacing(S["gap"])
        self.website = elided(dim=True)
        self.sections = Options(["Messages", "About"], name="Show")
        self.about = AboutAgent()
        self.pages = QStackedWidget()
        self.pages.addWidget(self.conversations)
        self.pages.addWidget(self.about)
        self.sections.currentIndexChanged.connect(self.pages.setCurrentIndex)
        layout.addLayout(
            row(label("Assistant", heading=True), self.website, self.reset)
        )
        layout.addLayout(row(self.sections, None))
        layout.addWidget(self.pages, 1)
        layout.addWidget(self.notice)
        layout.addWidget(self.attachments)
        layout.addWidget(self.ask)
        layout.addLayout(row(self.servers, self.stop_button, self.sending))
        self.setMinimumWidth(S["side-panel-media"] - S["rail"])

    def _attachment_area(self):
        self.tags = QVBoxLayout()
        self.tags.setSpacing(S["gap-tight"])
        self.attachments = QScrollArea(objectName="attachments")
        self.attachments.setAccessibleName("Files to send")
        self.attachments.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.attachments.setWidgetResizable(True)
        self.attachments.setWidget(panel("tagList", self.tags))
        self.attachments.hide()

    def sizeHint(self) -> QSize:
        return QSize(S["side-panel-media"], 2 * S["side-panel-media"])

    # --- conversation -------------------------------------------------------

    @property
    def conversation(self) -> Conversation | None:
        """The one in front."""
        return self.conversations.currentWidget()

    @property
    def approval(self) -> Approval | None:
        return self.conversation.approval if self.conversation else None

    @property
    def allow_button(self) -> QWidget:
        return self.conversation.cards["approval"].action

    @property
    def _busy(self) -> bool:
        return bool(self.conversation and self.conversation.busy)

    def _add(self, widget: QWidget, to: Conversation | None = None) -> None:
        (to or self.conversation).add(widget)

    def open_conversation(self) -> Conversation:
        """Start an empty conversation and show it."""
        conversation = Conversation()
        self.conversations.addWidget(conversation)
        self.show_conversation(conversation)
        return conversation

    def show_conversation(self, conversation: Conversation) -> None:
        self.conversations.setCurrentWidget(conversation)
        self._refresh()

    def close_conversation(self, conversation: Conversation) -> None:
        self.conversations.removeWidget(conversation)
        conversation.deleteLater()

    def _boxed(self, name: str, *items) -> QWidget:
        layout = QVBoxLayout()
        layout.setContentsMargins(*([S["gap"]] * 4))
        layout.setSpacing(S["gap"])
        for item in items:
            layout.addWidget(item) if isinstance(
                item, QWidget
            ) else layout.addLayout(item)
        return panel(name, layout)

    def add_you(self, text: str) -> None:
        self._add(self._boxed("you", TextBlock(text)))

    def add_said(self, text: str, to: Conversation | None = None) -> None:
        self._add(TextBlock(text), to)

    def add_did(self, text: str, result: str, ok: bool, to=None) -> None:
        line = QWidget()
        words = TextBlock(
            clean(text) if ok else f"{clean(text)}: {clean(result)[:300]}"
        )
        line.setLayout(row(self._result(ok), words))
        preview = html.escape(clean(result)[:1500]).replace("\n", "<br>")
        line.setToolTip(f"<p>{preview}</p>")
        self._add(line, to)

    @staticmethod
    def _result(ok: bool):
        mark = label("✓" if ok else "✕")
        mark.setProperty("state", "pass" if ok else "fail")
        mark.setAccessibleName("Succeeded" if ok else "Failed")
        mark.setAlignment(Qt.AlignmentFlag.AlignTop)
        return mark

    def _read_button(self, to) -> QPushButton:
        again = (to or self.conversation).again
        return button(again, self.read_again.emit)

    def add_problem(self, text: str, can_read: bool, to=None) -> None:
        self._add_problem(text, [self._read_button(to)] * can_read, to)

    def _add_problem(self, text: str, controls: list, to) -> None:
        line = QWidget()
        layout = QVBoxLayout(line)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(S["gap"])
        layout.addLayout(row(self._result(False), TextBlock(text)))
        for control in controls:
            layout.addLayout(row(control, None))
        self._add(line, to)

    def add_missing(self, part: str, text: str, to=None) -> None:
        """A part of the page was not found, and the user can pick it."""
        pick = button(
            f"Pick the {LABELS[part].lower()}",
            lambda: self.mend.emit(part, text),
            primary=True,
        )
        pick.setToolTip("Opens the page. Click it there, and the work goes on")
        controls = [pick]
        if part == "reply":
            controls.append(self._read_button(to))
        self._add_problem(text, controls, to)

    def add_changes(self, changes: list[Change], to=None) -> ChangesCard:
        card = ChangesCard(changes)
        card.switch.connect(lambda which: self.switch.emit(card, which))
        self._add(card, to)
        return card

    # --- request box ----------------------------------------------------------

    def set_busy(self, busy: bool, to: Conversation | None = None) -> None:
        to = to or self.conversation
        to.busy = busy
        for card in to.findChildren(ChangesCard):
            card.setEnabled(not busy)
        self._refresh()

    def set_problem(self, text: str) -> None:
        """Say what must be set up before a request can be sent; empty when all
        is ready."""
        if text != self._problem:
            self._problem = text
            self._refresh()

    def _refresh(self) -> None:
        answering = self.approval is not None
        self.notice.setText(self._problem if not self._busy else "")
        self.notice.setVisible(bool(self._problem) and not self._busy)
        waiting = self._busy and not answering
        self._send_state(answering, waiting)
        self.stop_button.setEnabled(self._busy)
        self.stop_button.setToolTip(
            "Stop this request" if self._busy else "No request is running."
        )
        self.ask.setPlaceholderText(
            "Or type what to do instead, and press Send"
            if answering
            else "Say what to do with it"
            if self.parts
            else (
                "Describe what you want done in this project. Type @ to send "
                "a file along"
            )
        )

    def _send_state(self, answering, waiting):
        self.sending.show(waiting, "Send")
        self.send_button.setEnabled(
            answering or not (self._busy or self._problem)
        )
        self.send_button.setToolTip(
            "Wait for a reply or press Stop."
            if waiting
            else "Send your instructions instead [Enter]"
            if answering
            else self._problem or "Send the request [Enter]"
        )

    def add_part(self, part: Part) -> None:
        if part not in self.parts:
            self._set_parts([*self.parts, part])
        self.ask.setFocus()

    def take_parts(self) -> list[Part]:
        parts = self.parts
        self._set_parts([])
        return parts

    def _set_parts(self, parts: list[Part]) -> None:
        self.parts = parts
        while item := self.tags.takeAt(0):
            item.widget().hide()
            item.widget().deleteLater()
        for part in parts:
            name = elided(clean(part.title), filename=True)
            name.setToolTip(html.escape(clean(str(part.path))))
            name.setSizePolicy(
                QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
            )
            drop = close_button(
                lambda part=part: self._set_parts(
                    [p for p in self.parts if p is not part]
                ),
                f"Remove {clean(part.title)} from the request",
            )
            drop.setAccessibleName(drop.toolTip())
            part_row = panel(
                "part",
                row(name, drop, margins=(S["gap"], 0, S["gap-tight"], 0)),
            )
            part_row.setFixedHeight(S["bar-button"])
            self.tags.addWidget(part_row)
        self.attachments.setVisible(bool(parts))
        self.attachments.setFixedHeight(
            min(len(parts), 3) * (S["bar-button"] + self.tags.spacing())
        )
        self.tags.setContentsMargins(0, 0, 0, 0)
        self._refresh()

    def _submit(self) -> None:
        text = self.ask.toPlainText().strip()
        if not text or not self.send_button.isEnabled():
            return
        if self.approval:
            self.ask.clear()
            # An answer carries no files, but the AI can read what it is
            # pointed to.
            text += "".join(
                f"\nSee {part.title}." for part in self.take_parts()
            )
            self.add_you(text)
            self.decline.emit(self.approval, text)
        else:
            self.send.emit(text)
