"""The help tab: topics at the left, the chosen one beside them."""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QLineEdit,
    QListWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .theme import C, S, T, changed, code_font, row, wrapped

# The widths that Bear Design gives the topics and the text.
TOPICS, TEXT = 260, 760
SMALLEST, LARGEST, STEP = 75, 300, 25


@cache
def topics() -> dict[str, str]:
    """The topics of docs/HELP.md, which is a part of the built program."""
    here = Path(__file__)
    built = here.with_name("HELP.md")
    file = built if built.exists() else here.parents[2] / "docs" / "HELP.md"
    parts = re.split(r"^## (.+)\n", file.read_text("utf-8"), flags=re.M)
    return dict(zip(parts[1::2], map(str.strip, parts[2::2]), strict=True))


class _Text(QTextBrowser):
    """Ctrl and the wheel change the size of this text only."""

    def __init__(self) -> None:
        super().__init__()
        self.setOpenExternalLinks(True)
        self.setAccessibleName("Topic")
        self.document().setDocumentMargin(S["gap-group"])
        self.percent, self.words = 100, ""

    def show_words(self, words: str) -> None:
        self.words = words
        font = QFont(self.font())
        font.setPixelSize(round(T["body"] * self.percent / 100))
        self.document().setDefaultFont(font)
        self.setMarkdown(words)
        self._dress(font.pixelSize())

    def _dress(self, size: int) -> None:
        """What Qt's Markdown leaves out: room between paragraphs, the lines of
        tables in the program's colour, and its font for code."""
        code = code_font()
        code.setPixelSize(size)
        cursor = QTextCursor(self.document())
        block = self.document().begin()
        while block.isValid():
            cursor.setPosition(block.position())
            if table := cursor.currentTable():
                look = table.format()
                look.setBorderBrush(QColor(C["border"]))
                look.setBorderCollapse(True)
                look.setBorderStyle(look.BorderStyle.BorderStyle_Solid)
                look.setBottomMargin(0)
                look.setCellPadding(size / 3)
                table.setFormat(look)
            else:
                look = block.blockFormat()
                listed = block.textList()
                more = listed and block.next().textList() is listed
                look.setBottomMargin(size / 3 if more else size)
                cursor.setBlockFormat(look)
            for piece in [part.fragment() for part in block]:
                self._code(cursor, piece, code)
            block = block.next()

    @staticmethod
    def _code(cursor, piece, font) -> None:
        look = piece.charFormat()
        if look.fontFixedPitch():
            look.setFont(font)
            cursor.setPosition(piece.position())
            end = piece.position() + piece.length()
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            cursor.setCharFormat(look)

    def wheelEvent(self, event) -> None:
        if not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            super().wheelEvent(event)
            return
        step = STEP if event.angleDelta().y() > 0 else -STEP
        self.zoom_to(self.percent + step)
        event.accept()

    def zoom_to(self, percent: int) -> None:
        self.percent = max(SMALLEST, min(LARGEST, percent))
        where = self.verticalScrollBar().value()
        self.show_words(self.words)
        self.verticalScrollBar().setValue(where)

    def resizeEvent(self, event) -> None:
        # The bar stays at the edge, the lines do not get too long to read.
        bar = self.verticalScrollBar().sizeHint().width()
        spare = max(0, self.width() - bar - TEXT)
        self.setViewportMargins(0, 0, spare, 0)
        super().resizeEvent(event)


class HelpView(QWidget):
    """Works without a network, and with no project open."""

    def __init__(self) -> None:
        super().__init__(objectName="centre")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.search = QLineEdit(placeholderText="Search help")
        self.search.setAccessibleName("Search help")
        self.list = QListWidget()
        self.list.setAccessibleName("Topics")
        self.list.addItems(list(topics()))
        self.none = wrapped("No topic holds all these words.")
        self.none.hide()
        self.text = _Text()
        side = QWidget()
        side.setFixedWidth(TOPICS)
        lines = QVBoxLayout(side)
        lines.setContentsMargins(0, 0, 0, 0)
        lines.setSpacing(S["gap"])
        for part in (self.search, self.none, self.list):
            lines.addWidget(part)
        margins = [S["gap-group"]] * 4
        self.setLayout(row(side, self.text, spacing=S["gap"], margins=margins))
        self.layout().setStretch(1, 1)
        self.list.currentTextChanged.connect(self._show)
        self.search.textChanged.connect(self._filter)
        find = QShortcut(QKeySequence.StandardKey.Find, self)
        find.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        find.activated.connect(self._find)
        changed(QApplication.instance()).connect(self._recolor)
        self.start()

    def _recolor(self, *_args) -> None:
        self.text.show_words(self.text.words)

    def start(self) -> None:
        """Show what F1 is for."""
        self.search.clear()
        self.list.setCurrentRow(0)
        self.list.setFocus()

    def clear_search(self) -> bool:
        """The first Esc empties the search, the next one closes the help."""
        full = bool(self.search.text())
        self.search.clear()
        return full

    def _find(self) -> None:
        self.search.setFocus()
        self.search.selectAll()

    def _show(self, name: str) -> None:
        if name:
            self.text.show_words(f"## {name}\n\n{topics()[name]}")

    def _filter(self, text: str) -> None:
        words = text.casefold().split()
        found = [
            i
            for i, (name, body) in enumerate(topics().items())
            if all(word in f"{name}\n{body}".casefold() for word in words)
        ]
        for i in range(self.list.count()):
            self.list.setRowHidden(i, i not in found)
        self.none.setVisible(not found)
        if found and self.list.currentRow() not in found:
            self.list.setCurrentRow(found[0])
