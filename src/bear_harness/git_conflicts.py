"""Review the Git index stages and edit the result before staging."""

from __future__ import annotations

import re

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtGui import QColor, QTextCursor, QTextFormat
from PySide6.QtWidgets import QApplication, QPlainTextEdit, QTextEdit

from .git_conflict_ui import ConflictPanel
from .git_markers import expected_row, parse, source_rows
from .theme import C, changed, refresh_state
from .ui import clean


def _normalize(text: str) -> str:
    # QTextDocument drops the BOM and treats line breaks as paragraphs.
    return text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")


def _highlight(area: QPlainTextEdit, lines) -> None:
    marks = []
    for n in lines:
        mark = QTextEdit.ExtraSelection()
        mark.cursor = QTextCursor(area.document().findBlockByNumber(n))
        mark.format.setBackground(QColor(C["chosen-bg"]))
        mark.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
        marks.append(mark)
    area.setExtraSelections(marks)


class ConflictEditor(ConflictPanel):
    """The owner confirms whole-file choices and dispatches resolutions."""

    # Pass the Python dict intact. QVariantMap conversion strips leading BOMs.
    resolve = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._build_panel()
        self.load({})
        changed(QApplication.instance()).connect(self._paint)

    def load(self, info: dict) -> None:
        self._info = info
        self._index = 0
        self._hunks = []
        self._markers = []
        self.filename.setText(clean(info.get("path", "")))
        self._load_source(info)
        self._load_versions(info)
        self._enable_files(info)
        with QSignalBlocker(self.result):
            self.result.setPlainText(self._original)
        self.edit_panel.setVisible(self._editable)
        for key in ("previous", "next", "manual"):
            self.buttons[key].setVisible(self._editable)
        self._edited()
        if self._hunks:
            self._jump(0)

    def _load_source(self, info):
        # An empty file is a version. Only None means deletion.
        source = next(
            (
                info[key]
                for key in ("working", "ours", "theirs")
                if info.get(key) is not None
            ),
            "",
        )
        # A literal paragraph separator cannot round-trip through QTextDocument.
        self._binary = bool(info.get("binary")) or "\u2029" in source
        self._editable = bool(info) and not self._binary
        self._bom = "\ufeff" if source.startswith("\ufeff") else ""
        end = re.search(r"\r\n|\r|\n", source)
        self._newline = end[0] if end else "\n"
        self._original = _normalize(source) if self._editable else ""

    def _load_versions(self, info):
        self._versions = {}
        for key, area in self.sources.items():
            raw = info.get(key)
            absent = "No common base" if key == "base" else "Deleted"
            note = (
                absent
                if raw is None
                else "No preview"
                if self._binary
                else "Empty file"
            )
            area.setPlaceholderText(note)
            self._versions[key] = (
                _normalize(raw or "") if self._editable else ""
            )
            area.setPlainText(self._versions[key])

    def _enable_files(self, info):
        self._enable(
            "file_ours",
            info.get("ours") is not None,
            "Replace the file with the current version",
            "The current side deleted this file.",
        )
        self._enable(
            "file_theirs",
            info.get("theirs") is not None,
            "Replace the file with the incoming version",
            "The incoming side deleted this file.",
        )
        self._enable(
            "file_delete",
            True,
            "Remove this file and stage its deletion",
            "Select a conflict first.",
        )
        self._enable(
            "file_mark",
            self._binary and info.get("working") is not None,
            "Stage the file already on disk",
            "For text files, review and stage the result instead.",
        )
        self.more.setEnabled(bool(info))

    def _text(self) -> str:
        # Unlike toPlainText, keep non-breaking spaces intact.
        return self.result.document().toRawText().replace("\u2029", "\n")

    def dirty(self) -> bool:
        return self._editable and self._text() != self._original

    def _edited(self):
        self._hunks, self._markers = parse(self._text())
        self._index = min(self._index, max(len(self._hunks) - 1, 0))
        self._moved()
        self._paint()
        self._status()

    def _moved(self):
        line = self.result.textCursor().blockNumber()
        for index, hunk in enumerate(self._hunks):
            if hunk.first <= line <= hunk.last and index != self._index:
                self._index = index
                self._paint()
                self._status()
                return

    def _go(self, step):
        if self._hunks:
            self._jump((self._index + step) % len(self._hunks))

    def _jump(self, index):
        self._index = index
        self.result.setFocus()
        block = self.result.document().findBlockByNumber(
            self._hunks[index].first
        )
        self.result.setTextCursor(QTextCursor(block))
        self.result.centerCursor()
        self._paint()
        self._status()

    def _paint(self):
        active = self._hunks[self._index] if self._hunks else None
        _highlight(
            self.result,
            (
                i
                for i in self._markers
                if not active or active.first <= i <= active.last
            ),
        )
        for key, area in self.sources.items():
            lines = []
            if active:
                expected = expected_row(self._hunks, self._index, key)
                first, lines = source_rows(
                    self._versions[key],
                    getattr(active, key),
                    min(expected, area.blockCount() - 1),
                )
                area.setTextCursor(
                    QTextCursor(area.document().findBlockByNumber(first))
                )
                area.centerCursor()
            _highlight(area, lines)

    def _status(self):
        count = len(self._hunks)
        self.position.setText(f"{self._index + 1} of {count}" if count else "")
        text = self._message(count)
        self.message.setText(text)
        refresh_state(
            self.message,
            "warn" if text.startswith("⚠") else "pass" if self._info else "",
        )
        for key, tip in (
            ("previous", "Previous conflict"),
            ("next", "Next conflict"),
            ("ours", "Use the current lines for this conflict"),
            ("theirs", "Use the incoming lines for this conflict"),
            ("both", "Use the current lines followed by the incoming lines"),
        ):
            self._enable(key, count, tip, "No complete conflict blocks remain.")
        self._enable(
            "manual",
            self._editable and not self._markers,
            "Write and stage the edited result",
            text,
        )

    def _message(self, count):
        if not self._info:
            return "Select a conflicted file."
        elif self._binary:
            return (
                "⚠ This file cannot be edited here. "
                "Choose a version from Whole file."
            )
        elif count:
            return "⚠ Choose a version for this conflict or edit the result."
        elif self._markers:
            return "⚠ Remove the remaining conflict markers in Result."
        elif self._info.get("working") is None:
            return "⚠ Deleted on disk. Stage this result to restore the file."
        else:
            return "✓ No conflict markers. Review the result before staging."

    def _take(self, choice):
        if not self._hunks:
            return
        hunk = self._hunks[self._index]
        doc = self.result.document()
        # Use Qt block positions to count UTF-16 units, including emoji.
        cursor = QTextCursor(doc.findBlockByNumber(hunk.first))
        after = doc.findBlockByNumber(hunk.last + 1)
        end = after.position() if after.isValid() else doc.characterCount() - 1
        replacement = hunk.replacement(
            choice, self._versions, end == doc.characterCount() - 1
        )
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        cursor.insertText(replacement)
        if self._hunks:
            self._jump(self._index)
        else:
            self.result.setTextCursor(cursor)
            self.result.setFocus()

    def _stage(self, choice):
        if not self._info:
            return
        payload = {
            "path": self._info["path"],
            "version": self._info["version"],
            "choice": choice,
        }
        if choice == "manual":
            if not self._editable or self._markers:
                return
            payload["text"] = self._bom + self._text().replace(
                "\n", self._newline
            )
        self.resolve.emit(payload)
