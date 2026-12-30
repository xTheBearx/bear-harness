"""Background writes, overwrite confirmation and closing editor tabs."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QMessageBox, QWidget

from .editor_io import Reader, Source, Writer, read_bytes
from .editor_project import RECENT_LIMIT, Blank
from .editor_views import FileEditor
from .theme import M, refresh_state


class SaveFilesMixin:
    """Keep the write queue and close decisions on the editor pane."""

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
        self._finish_saving(editor, state)

    def _finish_saving(self, editor: FileEditor, state: str) -> None:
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
            if editor.dirty or editor in self._writes:
                continue
            try:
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
