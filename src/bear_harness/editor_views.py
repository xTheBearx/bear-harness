"""Code, file and diff views with line numbers and selection-aware edits."""

from __future__ import annotations

import difflib
import re
from pathlib import Path

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QTextCursor, QTextFormat
from PySide6.QtWidgets import QApplication, QPlainTextEdit, QTextEdit, QWidget

from .attach import Part
from .editor_io import Source, write_bytes
from .highlight import Highlighter, language_for
from .theme import C, S, T, changed, code_font
from .ui import clean

KEEP = QTextCursor.MoveMode.KeepAnchor


class Gutter(QWidget):
    def __init__(self, view: CodeView) -> None:
        super().__init__(view)
        self.view = view

    def paintEvent(self, event) -> None:
        view, painter = self.view, QPainter(self)
        painter.fillRect(event.rect(), QColor(C["editor"]))
        font = view.font()
        font.setPixelSize(round(T["small"] * view.zoom_percent / 100))
        painter.setFont(font)
        painter.setPen(QColor(C["muted"]))
        block = view.firstVisibleBlock()
        height = view.fontMetrics().height()
        while block.isValid():
            top = (
                view.blockBoundingGeometry(block)
                .translated(view.contentOffset())
                .top()
            )
            if top > event.rect().bottom():
                break
            area = QRect(0, int(top), self.width() - S["gap-group"], height)
            painter.drawText(
                area,
                Qt.AlignmentFlag.AlignRight,
                view.line_name(block.blockNumber()),
            )
            block = block.next()


class CodeView(QPlainTextEdit):
    """A text area with line numbers and highlighting."""

    zoom_requested = Signal(int)

    def __init__(self, path: Path) -> None:
        super().__init__()
        self.path = path
        self.setAccessibleName(clean(path.name))
        self.zoom_percent = 100
        self._tints = {}
        self.language = language_for(path)
        self.setFont(code_font())
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * 4)
        self.gutter = Gutter(self)
        self.highlighter = Highlighter(self.document(), self.language)
        self.blockCountChanged.connect(self._fit)
        self.updateRequest.connect(self._scrolled)
        self._fit()
        changed(QApplication.instance()).connect(self._recolor)

    def _recolor(self) -> None:
        self.set_zoom(self.zoom_percent)
        self.highlighter.retheme()
        self.tint(self._tints)
        self.gutter.update()

    def set_zoom(self, percent: int) -> None:
        self.zoom_percent = percent
        font = code_font()
        font.setPixelSize(round(T["body"] * percent / 100))
        self.setFont(font)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * 4)
        self._fit()
        self.gutter.update()

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if delta := event.angleDelta().y():
                self.zoom_requested.emit(1 if delta > 0 else -1)
            event.accept()
            return
        super().wheelEvent(event)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            # Let the pane open local files without inserting their URLs.
            event.ignore()
            return
        super().dragEnterEvent(event)

    def line_name(self, index: int) -> str:
        return str(index + 1)

    def _fit(self) -> None:
        digits = max(4, len(str(self.blockCount())) + 1)
        width = (
            self.fontMetrics().horizontalAdvance("0") * digits
            + 2 * S["gap-group"]
        )
        self.setViewportMargins(width, 0, 0, 0)
        area = self.contentsRect()
        self.gutter.setGeometry(area.left(), area.top(), width, area.height())

    def _scrolled(self, rect, dy: int) -> None:
        if dy:
            self.gutter.scroll(0, dy)
        else:
            self.gutter.update(0, rect.y(), self.gutter.width(), rect.height())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def go_to(self, line: int) -> None:
        """Lines count from 1."""
        self.setTextCursor(
            QTextCursor(self.document().findBlockByNumber(line - 1))
        )
        self.centerCursor()

    def tint(self, lines: dict[int, str]) -> None:
        """Colour whole lines."""
        self._tints = lines
        out = []
        for index, color in lines.items():
            extra = QTextEdit.ExtraSelection()
            extra.format.setBackground(QColor(C[color]))
            extra.format.setProperty(
                QTextFormat.Property.FullWidthSelection, True
            )
            extra.cursor = QTextCursor(self.document().findBlockByNumber(index))
            out.append(extra)
        self.setExtraSelections(out)


class FileEditor(CodeView):
    """One open file. Encoding and line endings are kept as they were."""

    def __init__(self, path: Path, source: Source | None = None) -> None:
        source = source or Source.read(path)
        super().__init__(path)
        self.cursorPositionChanged.connect(self._mark_line)
        self._opened = False
        self.saving = False
        self.load(source)

    def load(self, source: Source | None = None) -> None:
        """Read the file and keep the cursor and scroll position."""
        source = source or Source.read(self.path)
        self.disk, self.encoding, self.newline = (
            source.data,
            source.encoding,
            source.newline,
        )
        spot = self.textCursor().position()
        scroll = self.verticalScrollBar().value()
        self._show(source.text)
        cursor = self.textCursor()
        cursor.setPosition(min(spot, self.document().characterCount() - 1))
        self.setTextCursor(cursor)
        self.verticalScrollBar().setValue(scroll)
        self.document().setModified(False)
        self._mark_line()

    def _show(self, text: str) -> None:
        """Replace changed lines so Ctrl+Z can restore the originals."""
        old, new = self.document().toRawText().split("\u2029"), text.split("\n")
        if self._opened and old != new:
            most = min(len(old), len(new)) - 1
            top = next((i for i in range(most) if old[i] != new[i]), most)
            most -= top
            end = next(
                (i for i in range(most) if old[-1 - i] != new[-1 - i]), most
            )
            cursor = QTextCursor(self.document().findBlockByNumber(top))
            last = self.document().findBlockByNumber(len(old) - end - 1)
            cursor.setPosition(last.position() + last.length() - 1, KEEP)
            cursor.insertText("\n".join(new[top : len(new) - end]))
        if (
            not self._opened
            or self.document().toRawText().split("\u2029") != new
        ):
            self.setPlainText(text)
        self._opened = True

    def part(self) -> Part:
        """The selected lines, or the whole file if nothing is selected."""
        if not self.textCursor().hasSelection():
            return Part(self.path)
        return Part(
            self.path, self._selected_blocks()[0] + 1, self._selected_lines()
        )

    def encoded(self) -> bytes:
        # Only toRawText() preserves nonbreaking spaces.
        text = self.document().toRawText().replace("\u2029", "\n")
        return text.replace("\n", self.newline).encode(self.encoding)

    def save(self) -> None:
        """Raises OSError or UnicodeEncodeError."""
        data = self.encoded()
        write_bytes(self.path, data)
        self.disk = data
        self.document().setModified(False)

    @property
    def dirty(self) -> bool:
        return self.saving or self.document().isModified()

    def _mark_line(self) -> None:
        self.tint({self.textCursor().blockNumber(): "current"})

    def keyPressEvent(self, event) -> None:
        cursor = self.textCursor()
        if event.key() == Qt.Key.Key_Tab and cursor.hasSelection():
            self.indent()
        elif event.key() == Qt.Key.Key_Tab:
            self.insertPlainText(self._tab())
        elif event.key() == Qt.Key.Key_Backtab:
            self.unindent()
        elif (
            event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and not event.modifiers()
        ):
            before = cursor.block().text()[: cursor.positionInBlock()]
            super().keyPressEvent(event)
            self.insertPlainText(re.match(r"[ \t]*", before)[0])
        else:
            super().keyPressEvent(event)

    def _tab(self) -> str:
        return (
            "\t" if self.language.key == "make" else " " * self.language.indent
        )

    def indent(self) -> None:
        self._each_line(lambda line: self._tab() + line if line else line)

    def unindent(self) -> None:
        self._each_line(
            lambda s: re.sub(rf"^(\t| {{1,{self.language.indent}}})", "", s)
        )

    def duplicate_lines(self) -> None:
        """Copy the selected lines and select the same part of the copy."""
        lines, last = self._selected_lines(), self._selected_blocks()[1]
        self._put(
            (last, last),
            [self.document().findBlockByNumber(last).text(), *lines],
            lines,
        )

    def move_lines_up(self) -> None:
        first, last = self._selected_blocks()
        if first:
            above = self.document().findBlockByNumber(first - 1).text()
            self._put(
                (first - 1, last),
                [*self._selected_lines(), above],
                [above],
                back=True,
            )

    def move_lines_down(self) -> None:
        first, last = self._selected_blocks()
        if last + 1 < self.blockCount():
            below = self.document().findBlockByNumber(last + 1).text()
            self._put(
                (first, last + 1), [below, *self._selected_lines()], [below]
            )

    def delete_lines(self) -> None:
        first, last = self._selected_blocks()
        cursor = self._lines(first, last)
        if last + 1 < self.blockCount():
            cursor.movePosition(QTextCursor.MoveOperation.NextBlock, KEEP)
        elif first:
            end = cursor.position()
            cursor.setPosition(cursor.selectionStart() - 1)
            cursor.setPosition(end, KEEP)
        cursor.removeSelectedText()

    def _lines(self, first: int, last: int) -> QTextCursor:
        """Select whole lines except the final line break."""
        cursor = QTextCursor(self.document().findBlockByNumber(first))
        block = self.document().findBlockByNumber(last)
        cursor.setPosition(block.position() + block.length() - 1, KEEP)
        return cursor

    def _put(
        self,
        span: tuple[int, int],
        lines: list,
        moved: list,
        back: bool = False,
    ) -> None:
        """Replace lines and shift the selection by the size of `moved`."""
        cursor = self.textCursor()
        spots = cursor.anchor(), cursor.position()
        # Qt counts some characters as two.
        step = sum(len(s.encode("utf-16-le")) // 2 + 1 for s in moved) * (
            -1 if back else 1
        )
        self._lines(*span).insertText("\n".join(lines))
        end = self.document().characterCount() - 1
        cursor = self.textCursor()
        cursor.setPosition(min(spots[0] + step, end))
        cursor.setPosition(min(spots[1] + step, end), KEEP)
        self.setTextCursor(cursor)

    def toggle_comment(self) -> None:
        mark = self.language.comment
        if not mark:
            return
        lines = [s for s in self._selected_lines() if s.strip()]
        if lines and all(s.lstrip().startswith(mark) for s in lines):
            self._each_line(
                lambda s: re.sub(rf"^(\s*){re.escape(mark)} ?", r"\1", s)
            )
        else:
            self._each_line(
                lambda s: re.sub(r"^(\s*)(?=\S)", rf"\g<1>{mark} ", s)
            )

    def _selected_blocks(self) -> tuple[int, int]:
        cursor = self.textCursor()
        document = self.document()
        first = document.findBlock(cursor.selectionStart())
        last = document.findBlock(
            max(cursor.selectionStart(), cursor.selectionEnd() - 1)
        )
        return first.blockNumber(), last.blockNumber()

    def _selected_lines(self) -> list[str]:
        first, last = self._selected_blocks()
        return [
            self.document().findBlockByNumber(i).text()
            for i in range(first, last + 1)
        ]

    def _each_line(self, change) -> None:
        first, last = self._selected_blocks()
        cursor = QTextCursor(self.document())
        cursor.beginEditBlock()
        for i in range(first, last + 1):
            block = self.document().findBlockByNumber(i)
            new = change(block.text())
            if new != block.text():
                self._lines(i, i).insertText(new)
        cursor.endEditBlock()


class DiffView(CodeView):
    """Show the file with proposed additions and removals highlighted."""

    def __init__(self, path: Path, before: str, after: str) -> None:
        self.names: list[str] = []
        super().__init__(path)
        self.setReadOnly(True)
        self.setAccessibleName(f"Proposed changes to {clean(path.name)}")
        old, new = before.splitlines(), after.splitlines()
        lines, tints = [], {}
        self.added = self.removed = 0
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(
            None, old, new, autojunk=False
        ).get_opcodes():
            if tag != "equal":
                for line in old[i1:i2]:
                    tints[len(lines)] = "removed"
                    lines.append(line)
                    self.names.append("-")
                self.removed += i2 - i1
                self.added += j2 - j1
            for j in range(j1, j2):
                if tag != "equal":
                    tints[len(lines)] = "added"
                lines.append(new[j])
                self.names.append(("+ " if tag != "equal" else "") + str(j + 1))
        self.setPlainText("\n".join(clean(s) for s in lines))
        self.tint(tints)
        if tints:
            self.setTextCursor(
                QTextCursor(self.document().findBlockByNumber(min(tints)))
            )

    def line_name(self, index: int) -> str:
        return self.names[index] if index < len(self.names) else ""

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.centerCursor()
