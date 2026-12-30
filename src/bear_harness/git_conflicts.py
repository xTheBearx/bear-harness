"""Review the Git index stages and edit the result before staging."""

from __future__ import annotations

import re
from dataclasses import dataclass

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QKeySequence,
    QTextCursor,
    QTextFormat,
)
from PySide6.QtWidgets import (
    QApplication,
    QMenu,
    QPlainTextEdit,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .theme import (
    C,
    S,
    button,
    changed,
    code_font,
    elided,
    label,
    panel,
    refresh_state,
    row,
)
from .ui import clean


@dataclass(frozen=True)
class _Hunk:
    first: int
    last: int
    ours: str
    theirs: str
    base: str | None


# Accept merge, diff3 and zdiff3 styles with custom marker lengths.
_MARKER = re.compile(r"(<{7,}|\|{7,}|={7,}|>{7,})(?:[ \t].*)?$")


def _normalize(text: str) -> str:
    # QTextDocument drops the BOM and treats line breaks as paragraphs.
    return text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")


def _parse(text: str) -> tuple[list[_Hunk], list[int]]:
    """Replace complete blocks only. Stray markers prevent staging."""
    lines = text.split("\n")
    markers = []
    hunks = []
    parts = []
    for i, line in enumerate(lines):
        if not (match := _MARKER.fullmatch(line)):
            continue
        markers.append(i)
        token = match[1]
        if token[0] == "<":
            parts = [(i, token)]
        elif parts and len(token) == len(parts[0][1]):
            parts.append((i, token))
        else:
            parts = []
        if token[0] != ">" or not parts:
            continue
        if "".join(s[0] for _, s in parts) in ("<=>", "<|=>"):
            first, *base, divider, last = (n for n, _ in parts)

            def between(start, end):
                return "".join(line + "\n" for line in lines[start + 1 : end])

            hunks.append(
                _Hunk(
                    first,
                    last,
                    between(first, base[0] if base else divider),
                    between(divider, last),
                    between(base[0], divider) if base else None,
                )
            )
        parts = []
    return hunks, markers


def _area(title: str, *, editable=False) -> QPlainTextEdit:
    area = QPlainTextEdit()
    area.setAccessibleName(title)
    area.setReadOnly(not editable)
    area.setFont(code_font())
    area.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    area.setTabChangesFocus(True)
    area.setTabStopDistance(area.fontMetrics().horizontalAdvance(" ") * 4)
    return area


def _highlight(area: QPlainTextEdit, lines) -> None:
    marks = []
    for n in lines:
        mark = QTextEdit.ExtraSelection()
        mark.cursor = QTextCursor(area.document().findBlockByNumber(n))
        mark.format.setBackground(QColor(C["chosen-bg"]))
        mark.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
        marks.append(mark)
    area.setExtraSelections(marks)


def _column(*items) -> QWidget:
    widget = QWidget()
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(S["gap"])
    for item in items:
        layout.addWidget(item)
    return widget


def _bar(*items):
    gap, pad = S["gap"], S["field-pad"]
    return panel("strip", row(*items, margins=(gap, pad, gap, pad)))


class ConflictEditor(QWidget):
    """The owner confirms whole-file choices and dispatches resolutions."""

    # Pass the Python dict intact. QVariantMap conversion strips leading BOMs.
    resolve = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        header = self._make_header()
        self._build_sources()
        buttons = self.buttons
        self.result = _area("Result", editable=True)
        self.result.setPlaceholderText("Edit the result here.")
        self.result.textChanged.connect(self._edited)
        self.result.cursorPositionChanged.connect(self._moved)
        self.result_bar = _bar(
            label("Result", heading=True),
            None,
            buttons["ours"],
            buttons["theirs"],
            buttons["both"],
        )
        self.split = QSplitter(Qt.Orientation.Vertical)
        self.split.setChildrenCollapsible(False)
        self.split.addWidget(self.sources_panel)
        self.edit_panel = _column(self.result_bar, self.result)
        self.split.addWidget(self.edit_panel)
        self.split.setStretchFactor(0, 2)
        self.split.setStretchFactor(1, 3)
        self.message = label()
        self.message.setWordWrap(True)
        self.footer = _bar(self.message, buttons["manual"])
        self.footer.layout().setStretch(0, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(S["gap"])
        layout.addWidget(header)
        layout.addWidget(self.split, 1)
        layout.addWidget(self.footer)
        self.load({})
        changed(QApplication.instance()).connect(self._paint)

    def _make_header(self):
        self.commands: dict[str, QAction] = {}
        self.buttons = {}
        self._command(
            "previous",
            "Previous conflict",
            "Shift+F7",
            lambda: self._go(-1),
            "Previous",
        )
        self._command(
            "next", "Next conflict", "F7", lambda: self._go(1), "Next"
        )
        for n, (key, title) in enumerate(
            (
                ("ours", "Use current"),
                ("theirs", "Use incoming"),
                ("both", "Use both"),
            ),
            1,
        ):
            self._command(
                key, title, f"Ctrl+Alt+{n}", lambda k=key: self._take(k)
            )
        self._command(
            "manual",
            "Stage result",
            "Ctrl+Alt+Return",
            lambda: self._stage("manual"),
        )
        self.whole = QMenu(self)
        self.whole.setToolTipsVisible(True)
        for key, title in (
            ("ours", "Stage current file…"),
            ("theirs", "Stage incoming file…"),
            ("delete", "Stage deletion…"),
            ("mark", "Stage file on disk…"),
        ):
            self._command(
                "file_" + key, title, "", lambda k=key: self._stage(k)
            )
            self.whole.addAction(self.commands["file_" + key])
        self.more = button("Whole file ▾", self._show_menu)
        self.more.setToolTip("Stage one complete version or delete this file")
        self.filename = elided(filename=True)
        self.position = label(dim=True)
        header = _bar(
            self.filename,
            self.position,
            self.buttons["previous"],
            self.buttons["next"],
            self.more,
        )
        header.layout().setStretch(0, 1)
        return header

    def _build_sources(self):
        self.sources = {}
        self.sources_panel = QSplitter(Qt.Orientation.Horizontal)
        self.sources_panel.setChildrenCollapsible(False)
        for key, title, tip in (
            (
                "ours",
                "Current",
                "Git stage 2 (ours). During a rebase this is the new base.",
            ),
            (
                "base",
                "Base",
                "Git stage 1. The common ancestor before either change.",
            ),
            (
                "theirs",
                "Incoming",
                "Git stage 3 (theirs). During a rebase this is the "
                "replayed commit.",
            ),
        ):
            area = self.sources[key] = _area(title)
            heading = label(title, heading=True)
            heading.setContentsMargins(S["gap"], 0, 0, 0)
            heading.setToolTip(tip)
            area.setAccessibleDescription(tip)
            self.sources_panel.addWidget(_column(heading, area))

    def _command(self, name, text, shortcut, callback, short=None):
        action = self.commands[name] = QAction(text, self)
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
            action.setShortcutContext(
                Qt.ShortcutContext.WidgetWithChildrenShortcut
            )
        action.triggered.connect(lambda _: callback())
        self.addAction(action)
        if shortcut:
            self.buttons[name] = button(
                short or text, action.trigger, primary=name == "manual"
            )
            self.buttons[name].setAccessibleName(text)

    def _show_menu(self):
        self.whole.popup(self.more.mapToGlobal(self.more.rect().bottomLeft()))

    def populate_menu(self, menu: QMenu) -> None:
        """Share these same actions with the Git menu."""
        menu.setToolTipsVisible(True)
        for name, action in self.commands.items():
            if name in ("ours", "manual", "file_ours"):
                menu.addSeparator()
            menu.addAction(action)

    def _enable(self, name, active, tip, reason):
        action = self.commands[name]
        active = bool(self._info and active)
        action.setEnabled(active)
        if active and (shortcut := action.shortcut().toString()):
            tip += f" ({shortcut})"
        action.setToolTip(tip if active else reason)
        if name in self.buttons:
            self.buttons[name].setEnabled(active)
            self.buttons[name].setToolTip(action.toolTip())

    def load(self, info: dict) -> None:
        self._info = info
        self._index = 0
        self._hunks = []
        self._markers = []
        self.filename.setText(clean(info.get("path", "")))
        working = info.get("working")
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
            self._binary and working is not None,
            "Stage the file already on disk",
            "For text files, review and stage the result instead.",
        )
        self.more.setEnabled(bool(info))
        with QSignalBlocker(self.result):
            self.result.setPlainText(self._original)
        self.edit_panel.setVisible(self._editable)
        for key in ("previous", "next", "manual"):
            self.buttons[key].setVisible(self._editable)
        self._edited()
        if self._hunks:
            self._jump(0)

    def _text(self) -> str:
        # Unlike toPlainText, keep non-breaking spaces intact.
        return self.result.document().toRawText().replace("\u2029", "\n")

    def dirty(self) -> bool:
        return self._editable and self._text() != self._original

    def _edited(self):
        self._hunks, self._markers = _parse(self._text())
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
                # Ignore markers when counting the preceding lines.
                # Prefer a match there if the fragment occurs twice.
                expected = active.first
                for hunk in self._hunks[: self._index]:
                    fragment = getattr(hunk, key)
                    length = (
                        fragment if fragment is not None else hunk.ours
                    ).count("\n")
                    expected -= hunk.last + 1 - hunk.first - length
                first = min(expected, area.blockCount() - 1)
                fragment = getattr(active, key)
                if fragment:
                    source = self._versions[key]
                    count = fragment.count("\n")
                    rows = source.split("\n")
                    if rows[first : first + count] == fragment[:-1].split("\n"):
                        lines = range(first, first + count)
                    elif (
                        offset := ("\n" + source + "\n").find("\n" + fragment)
                    ) >= 0:
                        first = source.count("\n", 0, offset)
                        lines = range(first, first + count)
                area.setTextCursor(
                    QTextCursor(area.document().findBlockByNumber(first))
                )
                area.centerCursor()
            _highlight(area, lines)

    def _status(self):
        count = len(self._hunks)
        self.position.setText(f"{self._index + 1} of {count}" if count else "")
        if not self._info:
            text = "Select a conflicted file."
        elif self._binary:
            text = (
                "⚠ This file cannot be edited here. "
                "Choose a version from Whole file."
            )
        elif count:
            text = "⚠ Choose a version for this conflict or edit the result."
        elif self._markers:
            text = "⚠ Remove the remaining conflict markers in Result."
        elif self._info.get("working") is None:
            text = "⚠ Deleted on disk. Stage this result to restore the file."
        else:
            text = "✓ No conflict markers. Review the result before staging."
        self.message.setText(text)
        refresh_state(
            self.message,
            "warn" if text.startswith("⚠") else "pass" if self._info else "",
        )
        for key, tip in (
            ("previous", "Previous conflict"),
            ("next", "Next conflict"),
        ):
            self._enable(key, count, tip, "No complete conflict blocks remain.")
        for key, tip in (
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

    def _take(self, choice):
        if not self._hunks:
            return
        hunk = self._hunks[self._index]
        replacement = (
            hunk.ours + hunk.theirs
            if choice == "both"
            else getattr(hunk, choice)
        )
        doc = self.result.document()
        # Use Qt block positions to count UTF-16 units, including emoji.
        cursor = QTextCursor(doc.findBlockByNumber(hunk.first))
        after = doc.findBlockByNumber(hunk.last + 1)
        end = after.position() if after.isValid() else doc.characterCount() - 1
        # Git must put its closing marker on a new line even when the side did
        # not end in one. Do not add a final newline when taking that version.
        if replacement and end == doc.characterCount() - 1:
            last = (
                choice
                if choice != "both"
                else ("theirs" if hunk.theirs else "ours")
            )
            fragment = getattr(hunk, last)
            if not self._versions[last].endswith("\n") and self._versions[
                last
            ].endswith(fragment[:-1]):
                replacement = replacement[:-1]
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
