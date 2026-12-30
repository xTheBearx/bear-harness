"""The Assistant panel: the conversation, approvals and the request box."""

from __future__ import annotations

import html
import re

from PySide6.QtCore import QSize, QStringListModel, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QTextCursor, QTextOption
from PySide6.QtWidgets import (
    QCompleter,
    QFrame,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .attach import Part
from .backend import Approval
from .theme import (
    S,
    button,
    close_button,
    code_font,
    elided,
    label,
    panel,
    refresh_state,
    row,
)
from .tools import Change
from .ui import clean


class TextBlock(QTextEdit):
    """Selectable plain text that wraps anywhere and is as tall as its
    content."""

    def __init__(self, text: str) -> None:
        super().__init__(objectName="block")
        self.setReadOnly(True)
        self.setTabChangesFocus(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.document().setDocumentMargin(0)
        self.document().documentLayout().documentSizeChanged.connect(self._fit)
        self.setPlainText(clean(text))

    def _fit(self, size) -> None:
        # Text can change without a resize, e.g. "(undone)" on a wrapped file
        # name.
        self.setFixedHeight(int(size.height()) + S["gap-tight"])

    def wheelEvent(self, event) -> None:
        event.ignore()  # let the conversation scroll


class AskBox(QPlainTextEdit):
    """The request. Typing @ suggests project files to send along."""

    submitted = Signal()
    naming = Signal()  # an @ was typed, so the list of files is wanted

    def __init__(self, **options) -> None:
        super().__init__(**options)
        self.setAccessibleName("Request")
        self.setTabChangesFocus(True)
        self.setAccessibleDescription(
            "Enter sends. Shift+Enter starts a new line. @ adds a file."
        )
        self._names = QStringListModel(self)
        self.completer = QCompleter(self._names, self)
        self.completer.setWidget(self)
        self.completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.completer.popup().setObjectName("names")
        self.completer.activated[str].connect(self._insert)
        self._started = False
        self.textChanged.connect(self._suggest)

    def set_names(self, names: list[str]) -> None:
        if names != self._names.stringList():
            self._names.setStringList(names)
            self._suggest()

    def _typed(self) -> str | None:
        """What stands between an @ and the cursor."""
        cursor = self.textCursor()
        # QTextCursor indexes UTF-16 units. Slicing a Python str by that
        # index would also take characters *after* the cursor following an
        # emoji.
        cursor.setPosition(
            cursor.block().position(), QTextCursor.MoveMode.KeepAnchor
        )
        before = cursor.selectedText()
        found = re.search(r'(?:^|[\s(,])@("[^"]*|[^\s"@()]*)$', before)
        return found[1] if found else None

    def _suggest(self) -> None:
        typed = self._typed()
        if typed is None:
            self._started = False
            self.completer.popup().hide()
            return
        if not self._started:
            self._started = True
            self.naming.emit()
        name = typed.lstrip('"')
        self.completer.setCompletionPrefix(name)
        if (
            not self.completer.completionCount()
            or self.completer.currentCompletion() == name
        ):
            self.completer.popup().hide()
            return
        area = self.cursorRect()
        area.setLeft(0)
        area.setWidth(self.width())
        self.completer.complete(area)
        self.completer.popup().setCurrentIndex(
            self.completer.completionModel().index(0, 0)
        )

    def _insert(self, name: str) -> None:
        typed = self._typed()
        if typed is not None:
            cursor = self.textCursor()
            length = len(typed.encode("utf-16-le")) // 2
            cursor.setPosition(
                cursor.position() - length, QTextCursor.MoveMode.KeepAnchor
            )
            cursor.insertText(f'"{name}" ' if " " in name else f"{name} ")

    def keyPressEvent(self, event) -> None:
        enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        if self.completer.popup().isVisible() and (
            enter or event.key() == Qt.Key.Key_Tab
        ):
            event.ignore()  # it chooses the suggestion
        elif (
            enter and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            self.submitted.emit()
        else:
            super().keyPressEvent(event)


class ChangesCard(QFrame):
    """The files a turn changed, each with a button to undo that."""

    switch = Signal(object)  # the changes to undo, or to make again

    def __init__(self, changes: list[Change]) -> None:
        super().__init__(objectName="changes")
        self.changes = changes
        layout = QVBoxLayout(self)
        layout.setContentsMargins(*([S["gap"]] * 4))
        layout.setSpacing(S["gap"])
        layout.addWidget(label("Files changed", strong=True))
        self.rows = []
        for change in changes:
            name = TextBlock("")
            name.setFont(code_font())
            name.setProperty("filename", True)
            undo = button(
                "Undo", lambda change=change: self.switch.emit([change])
            )
            self.rows.append((name, undo))
            layout.addLayout(row(name, undo))
        self.every = button("Undo all", lambda: self.switch.emit(self._next()))
        self.every.setVisible(len(changes) > 1)
        layout.addLayout(row(self.every, None))
        self.refresh()

    def _next(self) -> list[Change]:
        return [c for c in self.changes if not c.undone] or self.changes

    def refresh(self) -> None:
        for change, (name, undo) in zip(self.changes, self.rows, strict=True):
            what = (
                "undone"
                if change.undone
                else "new"
                if change.before is None
                else ""
            )
            name.setPlainText(
                clean(change.name) + (f" ({what})" if what else "")
            )
            name.setToolTip(html.escape(clean(str(change.path))))
            undo.setText("Redo" if change.undone else "Undo")
            undo.setAccessibleName(
                f"{undo.text()} changes to {clean(change.name)}"
            )
        self.every.setText(
            "Redo all" if all(c.undone for c in self.changes) else "Undo all"
        )


class Conversation(QScrollArea):
    def __init__(self) -> None:
        super().__init__()
        self.setAccessibleName("Conversation")
        self.lines = QVBoxLayout()
        self.lines.setContentsMargins(0, 0, S["gap"], 0)
        self.lines.setSpacing(S["gap-group"])
        self.empty = label(
            "This chat is empty. Type a request below to start.", dim=True
        )
        self.empty.setWordWrap(True)
        self.lines.addWidget(self.empty)
        self.lines.addStretch(1)
        inner = QWidget(objectName="log")
        inner.setLayout(self.lines)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWidget(inner)
        # Stay at the end while things are added, unless the user scrolls back.
        self._follow = True
        bar = self.verticalScrollBar()
        bar.actionTriggered.connect(self._scrolling)
        bar.rangeChanged.connect(
            lambda _low, high: self._follow and bar.setValue(high)
        )

    def _scrolling(self, _action) -> None:
        bar = self.verticalScrollBar()
        self._follow = bar.sliderPosition() == bar.maximum()

    def add(self, widget: QWidget) -> None:
        self.empty.hide()
        self.lines.insertWidget(self.lines.count() - 1, widget)
        QTimer.singleShot(30, self, self._to_end)

    def _to_end(self) -> None:
        if self._follow:
            self.verticalScrollBar().setValue(
                self.verticalScrollBar().maximum()
            )


class AssistantPanel(QFrame):
    send = Signal(str)
    stop = Signal()
    new_chat = Signal()
    read_again = Signal()
    allow = Signal(object)
    always = Signal(object)
    decline = Signal(object, str)
    use_copied = Signal()
    copy_again = Signal()
    switch = Signal(
        object, object
    )  # a ChangesCard, and which of its changes to undo or redo

    def __init__(self) -> None:
        super().__init__(objectName="assistant")
        self.approval: Approval | None = None
        self._card: QWidget | None = None
        self._send_card: QWidget | None = None
        self._copy_card: QWidget | None = None
        self._busy = False
        self._problem = ""
        self.parts: list[Part] = []  # what goes along with the next request

        self.conversations = QStackedWidget()

        self.reset = button("New chat", self.new_chat.emit)
        self.notice = label(dim=True)
        self.notice.setWordWrap(True)
        self.ask = AskBox(objectName="ask")
        self.ask.setFixedHeight(3 * S["list-row"])
        self.ask.submitted.connect(self._submit)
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
        self.servers = elided("MCP not connected", dim=True)
        self.stop_button = button("Stop", self.stop.emit)
        self.send_button = button("Send", self._submit, primary=True)
        for control in (self.reset, self.stop_button, self.send_button):
            control.setSizePolicy(
                QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
            )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(*([S["gap-group"]] * 4))
        layout.setSpacing(S["gap"])
        self.website = elided(dim=True)
        layout.addLayout(
            row(label("Assistant", heading=True), self.website, self.reset)
        )
        layout.addWidget(self.conversations, 1)
        layout.addWidget(self.notice)
        layout.addWidget(self.attachments)
        layout.addWidget(self.ask)
        layout.addLayout(row(self.servers, self.stop_button, self.send_button))
        self.setMinimumWidth(S["side-panel-media"] - S["rail"])
        self._refresh()

    def sizeHint(self) -> QSize:
        return QSize(S["side-panel-media"], 2 * S["side-panel-media"])

    # --- conversation -------------------------------------------------------

    def _add(self, widget: QWidget) -> QWidget:
        self.conversations.currentWidget().add(widget)
        return widget

    def open_conversation(self) -> Conversation:
        """Start an empty conversation and show it."""
        conversation = Conversation()
        self.conversations.addWidget(conversation)
        self.conversations.setCurrentWidget(conversation)
        return conversation

    def show_conversation(self, conversation: Conversation) -> None:
        self.conversations.setCurrentWidget(conversation)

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

    def add_said(self, text: str) -> None:
        self._add(TextBlock(text))

    def add_did(self, text: str, result: str, ok: bool) -> None:
        line = QWidget()
        words = TextBlock(
            clean(text) if ok else f"{clean(text)}: {clean(result)[:300]}"
        )
        line.setLayout(row(self._result(ok), words))
        preview = html.escape(clean(result)[:1500]).replace("\n", "<br>")
        line.setToolTip(f"<p>{preview}</p>")
        self._add(line)

    @staticmethod
    def _result(ok: bool):
        mark = label("✓" if ok else "✕")
        mark.setProperty("state", "pass" if ok else "fail")
        mark.setAccessibleName("Succeeded" if ok else "Failed")
        mark.setAlignment(Qt.AlignmentFlag.AlignTop)
        return mark

    def add_problem(self, text: str, can_read: bool) -> None:
        line = QWidget()
        layout = QVBoxLayout(line)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(S["gap"])
        layout.addLayout(row(self._result(False), TextBlock(text)))
        if can_read:
            layout.addLayout(
                row(button("Read latest reply", self.read_again.emit), None)
            )
        self._add(line)

    def add_changes(self, changes: list[Change]) -> None:
        card = ChangesCard(changes)
        card.switch.connect(lambda which: self.switch.emit(card, which))
        self._add(card)

    # --- approvals ----------------------------------------------------------

    def show_approval(self, approval: Approval, summary: str) -> None:
        self.close_approval()
        self.approval = approval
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

    # --- request box --------------------------------------------------------

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        for card in self.findChildren(ChangesCard):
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
        self.send_button.setEnabled(
            answering or not (self._busy or self._problem)
        )
        self.send_button.setText("◐ Waiting…" if waiting else "Send")
        self.send_button.setToolTip(
            "Wait for a reply or press Stop."
            if waiting
            else "Send your instructions instead [Enter]"
            if answering
            else self._problem or "Send the request [Enter]"
        )
        refresh_state(self.send_button, "busy" if waiting else "")
        self.stop_button.setEnabled(self._busy)
        self.stop_button.setToolTip(
            "Stop this request" if self._busy else "No request is running."
        )
        self.reset.setEnabled(not self._busy)
        self.reset.setToolTip(
            "Wait for a reply or press Stop."
            if self._busy
            else "Start a new chat"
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
