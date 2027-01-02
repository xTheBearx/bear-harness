"""Conversation display, message entry and file change cards."""

from __future__ import annotations

import html
import re

from PySide6.QtCore import QStringListModel, Qt, QTimer, Signal
from PySide6.QtGui import QTextCursor, QTextOption
from PySide6.QtWidgets import (
    QCompleter,
    QFrame,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .theme import S, button, code_font, label, row
from .tools import Change
from .ui import clean

# The open questions, and how to say that they wait for the user.
ASKS = {
    "approval": "Waiting for your approval",
    "send": "Waiting for you to press send on the page",
    "copy": "Waiting for you to copy the AI's reply",
    "held": "Messages held back",
    "unknown": "Not known if a message arrived",
}
LEAD = "lead"  # the card of a request that a lead decides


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
        self.title = label("Files changed", strong=True)
        layout.addWidget(self.title)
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
        self.bring = button("Bring in…")
        self.bring.setToolTip("See these changes, and put them in the project")
        self.bring.hide()
        layout.addLayout(row(self.every, self.bring, None))
        self.refresh()

    def are_in_copy(self, look) -> None:
        """These files are in the copy of an agent. ``look`` shows them."""
        self.title.setText("Files changed in its copy")
        self.bring.clicked.connect(lambda: look())
        self.bring.show()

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
    """One chat: what was said, and what it waits for."""

    def __init__(self) -> None:
        super().__init__()
        self.busy = False
        self.approval = None  # the open Approval
        self.cards: dict[str, QWidget] = {}  # questions that are still open
        self.again = "Read latest reply"  # what helps after a problem
        self.mail: dict[int, QWidget] = {}  # cards of messages, by number
        self.said = ""  # the last words of the AI
        self.answers: set[int] = set()  # messages that are those words
        self.hint = ""  # what the user must do on the page
        self.news = ""  # how a turn ended that the user has not seen: ✓ or ✕
        self.copied = ""  # the message the user is to paste into the website
        self.returned: tuple[str, list] | None = None  # a request not sent
        self.setAccessibleName("Conversation")
        self._lay_out()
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

    def _lay_out(self) -> None:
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

    @property
    def asks(self) -> str:
        """What the user has to do, if anything."""
        waiting = (text for kind, text in ASKS.items() if kind in self.cards)
        return next(waiting, self.hint)

    @property
    def state(self) -> tuple[str, str]:
        """The kind of state and a few words on it, for the list of agents."""
        if self.asks:
            return "waits", self.asks
        if self.news == "✕":
            return "waits", "Ended with a problem"
        if card := self.cards.get(LEAD):
            return "busy", f"{card.decider} decides"
        if self.busy:
            return "busy", "At work"
        return "idle", "Done" if self.news else "Ready"

    @property
    def waits(self) -> bool:
        """Whether nothing more happens without the user."""
        return bool(self.asks or self.news == "✕")

    @property
    def sign(self) -> str:
        """The state for the tab. Nothing stands for an idle chat."""
        if self.asks:
            return "⚠"
        return "◐" if self.busy else self.news

    def put_card(self, kind: str, card: QWidget | None) -> None:
        """Show a question in the place of the last one of its kind."""
        if old := self.cards.pop(kind, None):
            old.hide()
            old.deleteLater()
        if card:
            self.cards[kind] = card
            self.add(card)

    def _to_end(self) -> None:
        if self._follow:
            self.verticalScrollBar().setValue(
                self.verticalScrollBar().maximum()
            )
