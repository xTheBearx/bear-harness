"""Open files in tabs and reconcile background reads with current edits."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QWidget

from .editor_io import Source
from .editor_project import RECENT_LIMIT, Blank
from .editor_views import CodeView, FileEditor
from .theme import badge


class OpenFilesMixin:
    """Tab lifetime, recent files and ticketed reads for EditorPane."""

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
            self._reload_if_current(path, expected, result)

    def _reload_if_current(
        self, path: Path, expected: bytes, result: Source
    ) -> None:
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
            self._remember(path)
            here = self.views.currentWidget()
            self._add(editor, path.name, self.close_page, here)
            self.tabs.set_icon(editor, badge(path.suffix, editor.language.key))
            self._connect_editor(editor)
            self._wrap(editor)
            self._title(editor)
            self.tabs.choose(editor)
            if isinstance(here, Blank):
                self._remove(here)
        self.tabs.choose(editor)
        editor.setFocus()

    def _connect_editor(self, editor):
        editor.document().modificationChanged.connect(
            lambda *_: self._title(editor)
        )
        editor.textChanged.connect(lambda: self._draft(editor))
        editor.cursorPositionChanged.connect(self.changed.emit)
        editor.selectionChanged.connect(self.bar.refresh)
        editor.document().undoAvailable.connect(lambda *_: self.bar.refresh())
        editor.document().redoAvailable.connect(lambda *_: self.bar.refresh())
        editor.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        editor.customContextMenuRequested.connect(
            lambda at: self._right_click(editor, at)
        )

    def _remember(self, path: Path) -> None:
        recent = [str(path), *(p for p in self._recent() if p != str(path))]
        self.saved.setValue("editor/recent", recent[:RECENT_LIMIT])
        if path in self.closed_files:
            self.closed_files.remove(path)

    def _title(self, editor: FileEditor) -> None:
        self._draft(editor)
        self.tabs.name(
            editor,
            editor.path.name + (" *" if editor.dirty else ""),
            str(editor.path),
        )
        self.changed.emit()
