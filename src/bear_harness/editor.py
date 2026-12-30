"""The Code editor tab: project files, open files and proposed changes."""

from __future__ import annotations

import difflib
import html
import re
from pathlib import Path

from PySide6.QtCore import (
    QDir,
    QRect,
    QRegularExpression,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QIcon,
    QPainter,
    QTextCursor,
    QTextDocument,
    QTextFormat,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QFileDialog,
    QFileSystemModel,
    QInputDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QSplitter,
    QStackedWidget,
    QTextEdit,
    QToolButton,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from .attach import Part
from .editor_io import Reader, Source, Writer, read_bytes, write_bytes
from .highlight import Highlighter, language_for
from .menus import EditBar
from .preferences import settings
from .recovery import Draft, Recovery
from .tabs import Tabs
from .theme import (
    C,
    Combo,
    M,
    S,
    T,
    badge,
    button,
    changed,
    code_font,
    label,
    panel,
    refresh_state,
    row,
)
from .ui import clean

RECENT_LIMIT = 10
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
            last,
            last,
            [self.document().findBlockByNumber(last).text(), *lines],
            lines,
        )

    def move_lines_up(self) -> None:
        first, last = self._selected_blocks()
        if first:
            above = self.document().findBlockByNumber(first - 1).text()
            self._put(
                first - 1,
                last,
                [*self._selected_lines(), above],
                [above],
                back=True,
            )

    def move_lines_down(self) -> None:
        first, last = self._selected_blocks()
        if last + 1 < self.blockCount():
            below = self.document().findBlockByNumber(last + 1).text()
            self._put(
                first, last + 1, [below, *self._selected_lines()], [below]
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
        first: int,
        last: int,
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
        self._lines(first, last).insertText("\n".join(lines))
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


class ProjectFiles(QFileSystemModel):
    """Look up badges at paint time to avoid caching old theme colours."""

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DecorationRole and index.column() == 0:
            if self.isDir(index):
                return QIcon()
            path = Path(self.fileName(index))
            return badge(path.suffix, language_for(path).key)
        return super().data(index, role)


class Blank(QWidget):
    """Project start page. Recent files open only on request."""

    def __init__(self, pane: EditorPane) -> None:
        super().__init__()
        self.title = label("Recent files", heading=True)
        self.recent = QListWidget()
        self.recent.setAccessibleName("Recent files")
        self.recent.setFont(code_font())
        self.recent.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.recent.setMaximumHeight(
            (S["list-row"] + S["gap-tight"]) * RECENT_LIMIT
        )
        self.recent.itemActivated.connect(
            lambda item: pane.open_async(item.data(Qt.ItemDataRole.UserRole))
        )
        self.words = label(dim=True)
        self.words.setWordWrap(True)
        self.new = button("New file…", pane.new_file)
        self.open = button("Open file…", pane.open_file, primary=True)
        self.project = button("Open project…", pane.browse.click)
        layout = QVBoxLayout(self)
        margin = S["gap-group"]
        layout.setContentsMargins(margin, margin, margin, margin)
        layout.setSpacing(S["gap"])
        layout.addWidget(self.title)
        layout.addWidget(self.recent)
        layout.addWidget(self.words)
        layout.addLayout(row(self.new, self.open, self.project, None))
        layout.addStretch()

    def populate(self, root: Path | None, files: list[Path]) -> None:
        self.recent.clear()
        self.title.setVisible(root is not None)
        self.recent.setVisible(bool(files))
        self.new.setVisible(root is not None)
        self.open.setVisible(root is not None)
        self.project.setVisible(root is None)
        if root is None:
            self.words.setText("Choose a project folder to start editing.")
            return
        self.words.setText(
            "Open a file from the list or drop one here."
            if files
            else "No recent files. Open a project file or drop one here."
        )
        for path in files:
            item = QListWidgetItem(clean(str(path.relative_to(root))))
            item.setData(Qt.ItemDataRole.UserRole, path)
            item.setToolTip(html.escape(clean(str(path))))
            self.recent.addItem(item)


class EditorPane(QWidget):
    """A tab per code window with a shared file list and toolbar."""

    changed = (
        Signal()
    )  # the current file, its position or its saved state changed
    attach = Signal(object)  # a Part to send along with the next request
    recovery_notice = Signal(str)

    def __init__(self, tabs: Tabs | None = None) -> None:
        super().__init__()
        self.root: Path | None = None
        self.diff: DiffView | None = None
        self.wrap = False

        self.setAcceptDrops(True)
        self.closed_files: list[Path] = []
        self.saved = settings()
        self.interactive = tabs is not None
        self.recovery: Recovery | None = None
        self._setup_io()
        self.zoom_percent = 100
        self._setup_project_tree()
        self.tabs = tabs or Tabs()
        self.tabs.chosen.connect(self._chosen)
        self.views = QStackedWidget()

        self._setup_find_controls()
        self._setup_find_bar()
        self._setup_files_panel()
        self._setup_splitter()
        self.bar = EditBar(self)
        self.changed.connect(self._refresh)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self.bar)
        self.loading = button("Cancel opening", self.cancel_opens)
        self.loading.hide()
        outer.addWidget(self.loading)
        outer.addWidget(self.splitter, 1)
        changed(QApplication.instance()).connect(self._recolor)
        self.new_window()

    def _setup_io(self) -> None:
        self.saving = False
        self._writes: list[FileEditor] = []
        self.writer = Writer(self)
        self.writer.finished.connect(
            self._written, Qt.ConnectionType.QueuedConnection
        )
        self._save_feedback = QTimer(self)
        self._save_feedback.setSingleShot(True)
        self._save_feedback.timeout.connect(self._show_save)
        self.reader = Reader(self)
        self.reader.finished.connect(
            self._read_done, Qt.ConnectionType.QueuedConnection
        )
        self._ticket = 0
        self._pending: dict[int, tuple[Path, bytes | None]] = {}

    def _setup_project_tree(self) -> None:
        self.model = ProjectFiles(self)
        self.model.setOption(
            QFileSystemModel.Option.DontUseCustomDirectoryIcons
        )
        self.model.setFilter(
            QDir.Filter.AllEntries
            | QDir.Filter.NoDotAndDotDot
            | QDir.Filter.AllDirs
        )
        self.tree = QTreeView()
        self.tree.setHeaderHidden(True)
        self.tree.setAccessibleName("Project files")
        self.tree.setIconSize(QSize(S["rail"], S["icon"]))
        self.tree.setIndentation(S["tree-indent"])
        self.tree.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.activated.connect(self._open_index)
        self.tree.clicked.connect(self._open_index)

        self.projects = Combo(
            Qt.TextElideMode.ElideLeft
        )  # the end of a path says most
        self.projects.setPlaceholderText("Choose a project folder")
        self.projects.setAccessibleName("Project folder")
        self.browse = button("Browse…")
        self.browse.setToolTip("Choose a project folder")
        self.browse.setAccessibleName("Choose a project folder")

    def _setup_find_controls(self) -> None:
        self.find_box, self.replace_box = QLineEdit(), QLineEdit()
        self.find_box.setPlaceholderText("Find")
        self.find_box.setAccessibleName("Find")
        self.find_box.returnPressed.connect(self.find)
        self.find_box.textEdited.connect(lambda *_: self.found.setText(""))
        self.replace_box.setPlaceholderText("Replace with")
        self.replace_box.setAccessibleName("Replace with")
        self.replace_box.returnPressed.connect(self.replace)
        self.found = label(dim=True)
        self.found.setMinimumWidth(
            self.found.fontMetrics().horizontalAdvance("9999 of 9999+")
        )
        self.match_case, self.whole_words = (
            QCheckBox("Match case"),
            QCheckBox("Whole words"),
        )
        self.replace_row = QWidget()
        self.replace_row.setLayout(
            row(
                self.replace_box,
                button("Replace", self.replace),
                button("Replace all", self.replace_all),
            )
        )

    def _setup_find_bar(self) -> None:
        bars = QVBoxLayout()
        bars.setContentsMargins(*([S["gap"]] * 4))
        bars.setSpacing(S["gap"])
        bars.addLayout(
            row(
                self.find_box,
                self.found,
                button("Previous", self.find_back),
                button("Next", self.find),
                button("Close", self.hide_find),
            )
        )
        bars.addLayout(row(self.match_case, self.whole_words, None))
        bars.addWidget(self.replace_row)
        self.find_bar = panel("strip", bars)
        self.find_bar.hide()

    def _setup_files_panel(self) -> None:
        files = QVBoxLayout()
        files.setContentsMargins(0, 0, 0, 0)
        files.setSpacing(0)
        hide = QToolButton(text="‹", toolTip="Hide project files")
        hide.setAccessibleName("Hide project files")
        hide.clicked.connect(self.toggle_files)
        files.addLayout(
            row(
                label("Project files", heading=True),
                None,
                hide,
                margins=(S["gap"], S["gap-tight"], S["gap"], S["gap-tight"]),
            )
        )
        files.addWidget(self.tree)
        self.files = panel("files", files)

    def _setup_splitter(self) -> None:
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        right.addWidget(self.find_bar)
        right.addWidget(self.views, 1)
        side = QWidget()
        side.setLayout(right)
        self.splitter = QSplitter()
        self.splitter.setHandleWidth(S["splitter"])
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self.files)
        self.splitter.addWidget(side)
        self.splitter.setStretchFactor(1, 1)
        width = self.saved.value("editor/width", S["side-panel"], type=int)
        width = max(S["rail"], min(width, S["page-fit"]))
        self.splitter.setSizes(
            [width, max(S["rail"], self.splitter.width() - width)]
        )
        self.files.setVisible(self.saved.value("editor/files", True, type=bool))
        self.splitter.splitterMoved.connect(self._resized)

    def _recolor(self) -> None:
        self.tree.viewport().update()
        for page in self.pages():
            if isinstance(page, CodeView):
                self.tabs.set_icon(
                    page, badge(page.path.suffix, page.language.key)
                )

    def _resized(self, *_args) -> None:
        self.saved.setValue("editor/width", self.splitter.sizes()[0])

    def files_visible(self) -> bool:
        return not self.files.isHidden()

    def set_files_visible(self, visible: bool) -> None:
        self.files.setVisible(visible)
        self.saved.setValue("editor/files", visible)
        self.changed.emit()

    def toggle_files(self) -> None:
        self.set_files_visible(not self.files_visible())

    def zoom_by(self, steps: int) -> None:
        new = self.zoom_percent + steps * 10 if steps else 100
        self.zoom_percent = max(50, min(300, new))
        for page in self.pages():
            if isinstance(page, CodeView):
                page.set_zoom(self.zoom_percent)
        self.changed.emit()

    # --- project

    def set_project(self, root: Path) -> None:
        self.finish_recovery()
        self.cancel_opens()
        self.closed_files.clear()
        self.root = root.resolve()
        self.bar.refresh()
        self._tidy()
        self.model.setRootPath(str(root))
        self.tree.setModel(self.model)
        self.tree.setRootIndex(self.model.index(str(root)))
        for column in range(1, self.model.columnCount()):
            self.tree.hideColumn(column)
        if self.interactive:
            try:
                self.recovery = Recovery(self.root)
            except (OSError, RuntimeError) as exc:
                self.recovery_notice.emit(
                    f"Crash recovery is unavailable. {exc}"
                )
            else:
                self.recovery.notice.connect(self.recovery_notice)
                self.recovery.found.connect(
                    self._recover, Qt.ConnectionType.QueuedConnection
                )
                self.recovery.scan()

    def finish_recovery(self) -> None:
        if self.recovery:
            self.recovery.finish()
            self.recovery = None

    def _ask_recovery(self, drafts: list[Draft]) -> str:
        box = QMessageBox(self)
        box.setWindowTitle("Bear Harness")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText("Restore unsaved edits from the previous session?")
        box.setInformativeText("Files on disk stay unchanged until you save.")
        box.setDetailedText(
            "\n".join(clean(str(d.path.relative_to(self.root))) for d in drafts)
        )
        restore = box.addButton(
            "Restore edits", QMessageBox.ButtonRole.AcceptRole
        )
        discard = box.addButton(
            "Discard edits", QMessageBox.ButtonRole.DestructiveRole
        )
        later = box.addButton("Ask later", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(restore)
        box.setEscapeButton(later)
        box.exec()
        if box.clickedButton() is restore:
            return "restore"
        return "discard" if box.clickedButton() is discard else "later"

    def _recover(self, drafts: list[Draft]) -> None:
        store = self.recovery
        if not store or store is not self.sender():
            return
        choice = self._ask_recovery(drafts) if drafts else "later"
        if self.recovery is not store:
            return
        deferred = set()
        for draft in drafts:
            path = draft.path
            current = self.editor_for(path)
            if choice == "later" or (current and current.dirty):
                deferred.add(path)
                continue
            if choice == "discard":
                store.owned.add(path)
                store.forget(path)
                continue
            # The old disk bytes are the save baseline. A newer external edit
            # must still trigger the usual overwrite question.
            self.open(path, draft.source)
            editor = self.editor_for(path)
            if current:
                editor.load(draft.source)
            editor._show(draft.text)
            editor.document().setModified(True)
            store.owned.add(path)
        store.ready(deferred)

    def _draft(self, editor: FileEditor) -> None:
        if self.recovery:
            self.recovery.changed(editor)

    def _open_index(self, index) -> None:
        if not self.model.isDir(index) and not QApplication.keyboardModifiers():
            self.open_async(Path(self.model.filePath(index)))

    def attach_selected(self) -> None:
        if not self.root:
            return
        for index in self.tree.selectionModel().selectedRows():
            if not self.model.isDir(index):
                self.attach.emit(Part(Path(self.model.filePath(index))))

    def _menu(self, point) -> None:
        if not self.root:
            return
        index = self.tree.indexAt(point)
        chosen = (
            Path(self.model.filePath(index)) if index.isValid() else self.root
        )
        folder = chosen if chosen.is_dir() else chosen.parent
        menu = QMenu(self)
        if folder is not chosen:
            menu.addAction(
                "Send along with the request",
                lambda: self.attach.emit(Part(chosen)),
            )
            menu.addSeparator()
        for text, make in (
            ("New file…", self.new_file),
            ("New folder…", self.new_folder),
        ):
            action = QAction(text, menu)
            action.triggered.connect(lambda _=False, make=make: make(folder))
            menu.addAction(action)
        menu.exec(self.tree.viewport().mapToGlobal(point))
        menu.deleteLater()

    def _ask_name(self, title: str, folder: Path) -> Path | None:
        where = "the project folder" if folder == self.root else folder.name
        name, ok = QInputDialog.getText(self, title, f"Name, in {where}:")
        name = name.strip()
        if not ok or not name:
            return None
        path = folder / name
        if path.name != name or path.exists():
            self.warn(
                f"{name} cannot be created: it exists already "
                "or is not a plain name."
            )
            return None
        return path

    def _folder(self) -> Path:
        """Where a new file goes: next to the one that is open."""
        editor = self.current()
        return editor.path.parent if editor else self.root

    def new_file(self, folder: Path | None = None) -> None:
        if self.root and (
            path := self._ask_name("New file", folder or self._folder())
        ):
            try:
                path.touch(exist_ok=False)
            except OSError as e:
                self.warn(str(e))
            else:
                self.open_async(path)

    def new_folder(self, folder: Path | None = None) -> None:
        if self.root and (
            path := self._ask_name("New folder", folder or self._folder())
        ):
            try:
                path.mkdir()
            except OSError as e:
                self.warn(str(e))

    # --- files

    def warn(self, text: str) -> None:
        box = QMessageBox(
            QMessageBox.Icon.Warning, "Bear Harness", text, parent=self
        )
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.exec()

    def pages(self) -> list[QWidget]:
        """The code windows, in the order of their tabs."""
        return [p for p in self.tabs.pages() if self.views.indexOf(p) >= 0]

    def editors(self) -> list[FileEditor]:
        return [p for p in self.pages() if isinstance(p, FileEditor)]

    def view(self) -> CodeView | None:
        """The file or proposed change in the code window used last."""
        page = self.views.currentWidget()
        return page if isinstance(page, CodeView) else None

    def current(self) -> FileEditor | None:
        page = self.view()
        return page if isinstance(page, FileEditor) else None

    def _chosen(self, page: QWidget) -> None:
        if self.views.indexOf(page) >= 0:
            self.views.setCurrentWidget(page)
            self.changed.emit()

    def _add(
        self, page: QWidget, name: str, on_close, after: QWidget | None = None
    ) -> None:
        if isinstance(page, CodeView):
            page.zoom_requested.connect(self.zoom_by)
            page.set_zoom(self.zoom_percent)
        self.views.addWidget(page)
        pages = self.pages()
        self.tabs.add(
            page, name, on_close, after or (pages[-1] if pages else None)
        )
        self._tidy()

    def _remove(self, page: QWidget) -> None:
        """Close a code window. There is always one left."""
        if self.recovery and isinstance(page, FileEditor):
            self.recovery.forget(page.path)
        if self.pages() == [page]:
            self.new_window()
        rest = self.tabs.latest(p for p in self.pages() if p is not page)
        if self.tabs.page() is page:
            self.tabs.choose(rest)
        elif self.views.currentWidget() is page:
            self.views.setCurrentWidget(rest)
        self.tabs.remove(page)
        self.views.removeWidget(page)
        page.deleteLater()
        self._tidy()
        self.changed.emit()

    def _tidy(self) -> None:
        for page in (pages := self.pages()):
            if isinstance(page, Blank):
                self.tabs.closer(page).setVisible(len(pages) > 1)
                page.populate(self.root, self.recent_files())

    def new_window(self) -> Blank:
        """Add an empty code window for the next file opened here."""
        page = Blank(self)
        self._add(page, "Code", self.close_page)
        return page

    def editor_for(self, path: Path) -> FileEditor | None:
        return next((e for e in self.editors() if e.path == path), None)

    def _recent(self) -> list[str]:
        paths = self.saved.value("editor/recent") or []
        if not isinstance(paths, list):
            paths = [paths]
        return [p for p in paths if isinstance(p, str) and p]

    def recent_files(self) -> list[Path]:
        """Show only files that belong to the open project."""
        if not self.root:
            return []
        return [
            Path(p) for p in self._recent() if Path(p).is_relative_to(self.root)
        ]

    def open_file(self) -> None:
        if not self.root:
            return
        dialog = QFileDialog(self, "Open file", str(self.root))
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setFileMode(QFileDialog.FileMode.ExistingFiles)
        dialog.setOption(QFileDialog.Option.DontUseNativeDialog)
        dialog.filesSelected.connect(self._open_files)
        dialog.open()

    def _open_files(self, names: list[str]) -> None:
        for name in names:
            self.open_async(Path(name))

    def dragEnterEvent(self, event) -> None:
        urls = event.mimeData().urls()
        if self.root and urls and all(url.isLocalFile() for url in urls):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()

    def dropEvent(self, event) -> None:
        urls = event.mimeData().urls()
        if self.root and urls and all(url.isLocalFile() for url in urls):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self._open_files([url.toLocalFile() for url in urls])

    def cancel_opens(self) -> None:
        self._pending.clear()
        self.loading.hide()

    def _schedule(self, path: Path, expected: bytes | None) -> None:
        if self.root and not any(p == path for p, _ in self._pending.values()):
            self._ticket += 1
            self._pending[self._ticket] = path, expected
            self.reader.start(self._ticket, path, self.root)

    def open_async(self, path: Path) -> None:
        if not self.root:
            return
        if editor := self.editor_for(path):
            self.tabs.choose(editor)
            editor.setFocus()
            return
        # A pending refresh must allow a closed tab to reopen.
        for ticket, (pending, data) in list(self._pending.items()):
            if path == pending and data is not None:
                del self._pending[ticket]
        self._schedule(path, None)
        self.loading.setText("◐ Opening files…   Cancel")
        self.loading.show()

    def refresh_files_async(self) -> None:
        """Reload unedited files asynchronously on focus changes."""
        for editor in self.editors():
            if not editor.dirty and editor not in self._writes:
                self._schedule(editor.path, editor.disk)

    def _read_done(
        self, ticket: int, path: Path, result: Source | Exception
    ) -> None:
        if ticket not in self._pending:
            return  # a cancelled request or a previous project
        _, expected = self._pending.pop(ticket)
        if not any(data is None for _, data in self._pending.values()):
            self.loading.hide()
        if expected is None:
            if isinstance(result, Exception):
                self.warn(f"{path.name}: {result}")
            else:
                self.open(path, result)
        elif isinstance(result, Source) and result.data != expected:
            editor = self.editor_for(path)
            if (
                editor
                and not editor.dirty
                and editor.disk is expected
                and editor not in self._writes
            ):
                editor.load(result)

    def reopen(self) -> None:
        if self.closed_files:
            self.open_async(self.closed_files.pop())
            self.changed.emit()

    def open(self, path: Path, source: Source | None = None) -> None:
        """Use a completed read or load an urgent file synchronously."""
        if source is None:
            path = path.resolve()
        editor = self.editor_for(path)
        if not editor:
            try:
                editor = FileEditor(path, source)
            except OSError as e:
                self.warn(f"{path.name}: {e}")
                return
            recent = [str(path), *(p for p in self._recent() if p != str(path))]
            self.saved.setValue("editor/recent", recent[:RECENT_LIMIT])
            if path in self.closed_files:
                self.closed_files.remove(path)
            here = self.views.currentWidget()
            self._add(editor, path.name, self.close_page, here)
            self.tabs.set_icon(editor, badge(path.suffix, editor.language.key))
            editor.document().modificationChanged.connect(
                lambda *_: self._title(editor)
            )
            editor.textChanged.connect(lambda: self._draft(editor))
            editor.cursorPositionChanged.connect(self.changed.emit)
            editor.selectionChanged.connect(self.bar.refresh)
            editor.document().undoAvailable.connect(
                lambda *_: self.bar.refresh()
            )
            editor.document().redoAvailable.connect(
                lambda *_: self.bar.refresh()
            )
            editor.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            editor.customContextMenuRequested.connect(
                lambda at: self._right_click(editor, at)
            )
            self._wrap(editor)
            self._title(editor)
            self.tabs.choose(editor)
            if isinstance(here, Blank):
                self._remove(here)
        self.tabs.choose(editor)
        editor.setFocus()

    def _title(self, editor: FileEditor) -> None:
        self._draft(editor)
        self.tabs.name(
            editor,
            editor.path.name + (" *" if editor.dirty else ""),
            str(editor.path),
        )
        self.changed.emit()

    def save_async(self) -> None:
        if editor := self.current():
            self._save_files([editor])

    def save_all_async(self) -> None:
        self._save_files(self.editors())

    def _save_files(self, files: list[FileEditor]) -> None:
        if self.saving:
            return
        self._writes = [editor for editor in files if editor.dirty]
        if self._writes:
            self.saving = True
            self.bar.refresh()
            self._show_save("busy")
            self._save_next()

    def _show_save(self, state: str = "") -> None:
        action = self.bar.actions_["save"]
        tool = self.bar.buttons.widgetForAction(action)
        style = Qt.ToolButtonStyle
        self._save_feedback.stop()
        refresh_state(tool, state)
        if not state:
            tool.setToolButtonStyle(style.ToolButtonIconOnly)
            tool.setText(action.text())
            return
        tool.setToolButtonStyle(style.ToolButtonTextOnly)
        tool.setText(
            {"busy": "◐ Saving…", "pass": "✓ Saved", "fail": "✕ Not saved"}[
                state
            ]
        )
        if state != "busy":
            self._save_feedback.start(M["outcome-ms"])

    def _save_next(self) -> None:
        editor = self._writes[0]
        try:
            data = editor.encoded()
        except UnicodeEncodeError as exc:
            self._written(None, exc)
            return
        # Place Qt's undo marker at the snapshot, before any further typing.
        # Keep the dirty marker visible until the commit succeeds.
        editor.saving = True
        editor.document().setModified(False)
        self.writer.start(editor.path, editor.disk, data)

    def _written(
        self,
        data: bytes | None,
        error: OSError | UnicodeEncodeError | bytes | None,
    ) -> None:
        """Resolve conflicts on the GUI thread and recheck before commit."""
        editor = self._writes[0]
        if isinstance(error, bytes):
            if self.confirm(
                f"{editor.path.name} was changed outside the editor. "
                "Overwrite it?",
                "Overwrite",
            ):
                self.writer.start(editor.path, error, data)
                return
            state = ""
        elif error is not None:
            self.warn(f"{editor.path.name} was not saved: {error}")
            state = "fail"
        else:
            editor.disk = data
            editor.saving = False
            self._title(editor)
            self._writes.pop(0)
            if self._writes:
                self._save_next()
                return
            state = "pass"
        if editor.saving:
            # Undo must never mark an aborted snapshot as saved.
            editor.saving = False
            editor.document().setModified(False)
            editor.document().setModified(True)
        self._writes.clear()
        self.saving = False
        self.changed.emit()
        self._show_save(state)

    def save(self, editor: FileEditor | None = None) -> bool:
        editor = editor or self.current()
        if not editor:
            return True
        try:
            on_disk = read_bytes(editor.path) if editor.path.exists() else None
            if on_disk not in (None, editor.disk) and not self.confirm(
                f"{editor.path.name} was changed outside the editor. "
                "Overwrite it?",
                "Overwrite",
            ):
                return False
            editor.save()
        except (OSError, UnicodeEncodeError) as e:
            self.warn(f"{editor.path.name} was not saved: {e}")
            return False
        return True

    def save_all(self) -> bool:
        return all(self.save(e) for e in self.editors() if e.dirty)

    def confirm(self, text: str, yes: str) -> bool:
        box = QMessageBox(
            QMessageBox.Icon.Question, "Bear Harness", text, parent=self
        )
        box.setTextFormat(Qt.TextFormat.PlainText)
        accept = box.addButton(yes, QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        return box.clickedButton() is accept

    def settle_unsaved(self, why: str) -> bool:
        """Offer to save changed files. Returns False if the user cancels."""
        if self.saving:
            self.warn("Wait for the files to finish saving.")
            return False
        dirty = [e for e in self.editors() if e.dirty]
        if not dirty:
            return True
        names = ", ".join(e.path.name for e in dirty)
        box = QMessageBox(
            QMessageBox.Icon.Question,
            "Bear Harness",
            f"Save changes to {names}?",
            parent=self,
        )
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setInformativeText(why)
        kinds = QMessageBox.StandardButton
        box.setStandardButtons(kinds.Save | kinds.Discard | kinds.Cancel)
        choice = box.exec()
        if choice == kinds.Save:
            return self.save_all()
        if choice == kinds.Discard and self.recovery:
            for editor in dirty:
                self.recovery.forget(editor.path)
        return choice == kinds.Discard

    def can_close(self) -> bool:
        page = self.views.currentWidget()
        return page is not self.diff and (
            len(self.pages()) > 1 or not isinstance(page, Blank)
        )

    def close_page(self, page: QWidget | None = None) -> None:
        page = page or self.views.currentWidget()
        if page in self._writes:
            self.warn("Wait for the file to finish saving.")
            return
        if page is self.diff:
            return  # a proposed change closes when it is answered
        if (
            isinstance(page, FileEditor)
            and page.dirty
            and not self.confirm(
                f"Close {page.path.name} and lose its unsaved changes?",
                "Close without saving",
            )
        ):
            return
        if isinstance(page, FileEditor):
            self.closed_files = [*self.closed_files, page.path][-RECENT_LIMIT:]
        self._remove(page)

    def close_all(self) -> None:
        self.cancel_opens()
        for page in self.pages():
            self._remove(page)

    def reload_unchanged(self) -> None:
        """Show what is on disk now, except in files with unsaved changes."""
        for editor in self.editors():
            try:
                if not editor.dirty and editor not in self._writes:
                    source = Source.read(editor.path)
                    if source.data != editor.disk:
                        editor.load(source)
            except OSError:
                pass  # deleted; keep showing the text so it can be saved again

    def show_disk(self, path: Path) -> None:
        """Discard edits and reload from disk. Close a missing file."""
        if editor := self.editor_for(path):
            try:
                editor.load()
            except FileNotFoundError:
                self._remove(editor)

    # --- proposed changes

    def show_diff(self, path: Path, before: str, after: str) -> DiffView:
        self.close_diff()
        self.diff = DiffView(path, before, after)
        self.diff.selectionChanged.connect(self.bar.refresh)
        self._wrap(self.diff)
        self._add(
            self.diff, f"{path.name} (proposed)", None, self.editor_for(path)
        )
        self.tabs.set_icon(
            self.diff, badge(path.suffix, self.diff.language.key)
        )
        self.tabs.choose(self.diff)
        return self.diff

    def close_diff(self) -> None:
        if diff := self.diff:
            if self.tabs.page() is diff and (
                editor := self.editor_for(diff.path)
            ):
                self.tabs.choose(editor)
            self.diff = None
            self._remove(diff)

    # --- editing

    def on(self, name: str):
        """A function that does something with the file that is open."""

        def act() -> None:
            tab = self.view()
            if hasattr(tab, name):
                getattr(tab, name)()
                tab.setFocus()

        return act

    def _refresh(self) -> None:
        self.bar.refresh()
        self.replace_row.setEnabled(self.current() is not None)

    def _right_click(self, editor: FileEditor, at) -> None:
        menu = self.bar.right_click_menu()
        menu.exec(editor.viewport().mapToGlobal(at))
        menu.deleteLater()

    def _wrap(self, view: CodeView) -> None:
        modes = QPlainTextEdit.LineWrapMode
        view.setLineWrapMode(modes.WidgetWidth if self.wrap else modes.NoWrap)

    def toggle_wrap(self) -> None:
        self.wrap = not self.wrap
        self.bar.actions_["wrap"].setChecked(self.wrap)
        for page in self.pages():
            if isinstance(page, CodeView):
                self._wrap(page)

    def go_to_line(self) -> None:
        if tab := self.view():
            now, last = tab.textCursor().blockNumber() + 1, tab.blockCount()
            line, ok = QInputDialog.getInt(
                self, "Go to line", f"Line, 1 to {last}:", now, 1, last
            )
            if ok:
                tab.go_to(line)
                tab.setFocus()

    def ask_about(self) -> None:
        if editor := self.current():
            self.attach.emit(editor.part())

    # --- find and replace

    def show_find(self, replace: bool = False) -> None:
        self.find_bar.show()
        self.replace_row.setVisible(replace)
        self.found.setText("")
        tab = self.view()
        if (
            tab
            and "\u2029" not in (text := tab.textCursor().selectedText())
            and text
        ):
            self.find_box.setText(text)
        self.find_box.setFocus()
        self.find_box.selectAll()

    def show_replace(self) -> None:
        self.show_find(replace=True)

    def hide_find(self) -> None:
        self.find_bar.hide()
        if tab := self.view():
            tab.setFocus()

    def _sought(self) -> QRegularExpression:
        # Qt's own search for whole words finds clk in clk_en.
        text = QRegularExpression.escape(self.find_box.text())
        options = QRegularExpression.PatternOption
        flags = options.UseUnicodePropertiesOption
        if not self.match_case.isChecked():
            flags |= options.CaseInsensitiveOption
        if self.whole_words.isChecked():
            text = rf"(?<!\w){text}(?!\w)"
        return QRegularExpression(text, flags)

    def _flags(self) -> QTextDocument.FindFlag:
        """Qt goes by this, whatever the expression says."""
        case = self.match_case.isChecked()
        return (
            QTextDocument.FindFlag.FindCaseSensitively
            if case
            else QTextDocument.FindFlag(0)
        )

    def find(self, back: bool = False) -> None:
        tab = self.view()
        if not tab or not self.find_box.text():
            return
        sought, flags = self._sought(), self._flags()
        if back:
            flags |= QTextDocument.FindFlag.FindBackward
        if not tab.find(sought, flags):  # wrap around
            cursor = tab.textCursor()
            move = QTextCursor.MoveOperation
            tab.moveCursor(move.End if back else move.Start)
            if not tab.find(sought, flags):
                tab.setTextCursor(cursor)
                self.found.setText("Not found")
                return
        self._count(tab, sought)

    def find_back(self) -> None:
        self.find(back=True)

    def _count(self, tab: CodeView, sought: QRegularExpression) -> None:
        """Show which one of how many is selected."""
        here, total, number = tab.textCursor().selectionStart(), 0, 0
        matches = sought.globalMatch(tab.document().toRawText())
        while matches.hasNext() and total < 9999:
            total += 1
            if matches.next().capturedStart() == here:
                number = total
        more = "+" if matches.hasNext() else ""
        self.found.setText(f"{number or '?'} of {total}{more}")

    def replace(self) -> None:
        """Replace the match that is selected, and go to the next one."""
        editor = self.current()
        if not editor or not self.find_box.text():
            return
        cursor = editor.textCursor()
        match = editor.document().find(
            self._sought(), cursor.selectionStart(), self._flags()
        )
        places = (cursor.selectionStart(), cursor.selectionEnd())
        if cursor.hasSelection() and places == (
            match.selectionStart(),
            match.selectionEnd(),
        ):
            cursor.insertText(self.replace_box.text())
        self.find()

    def replace_all(self) -> None:
        editor = self.current()
        if not editor or not self.find_box.text():
            return
        sought, new, count = self._sought(), self.replace_box.text(), 0
        whole = QTextCursor(editor.document())
        whole.beginEditBlock()  # one Ctrl+Z takes all of it back
        flags = self._flags()
        match = editor.document().find(sought, 0, flags)
        while not match.isNull():
            match.insertText(new)
            count += 1
            match = editor.document().find(sought, match.position(), flags)
        whole.endEditBlock()
        self.found.setText(f"{count} replaced" if count else "Not found")
