"""Project tree, file creation and recovery of unsaved drafts."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Protocol

from PySide6.QtCore import QDir, QSize, Qt
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFileSystemModel,
    QInputDialog,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QToolButton,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from .attach import Part
from .editor_views import FileEditor
from .highlight import language_for
from .recovery import Draft, Recovery
from .theme import Combo, S, badge, button, code_font, label, panel, row
from .ui import clean

RECENT_LIMIT = 10


class ProjectFiles(QFileSystemModel):
    """Look up badges at paint time to avoid caching old theme colours."""

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DecorationRole and index.column() == 0:
            if self.isDir(index):
                return QIcon()
            path = Path(self.fileName(index))
            return badge(path.suffix, language_for(path).key)
        return super().data(index, role)


class StartPageHost(Protocol):
    """Actions needed by a blank tab, independent of the full editor pane."""

    browse: QPushButton

    def open_async(self, path: Path) -> None: ...
    def open_file(self) -> None: ...
    def new_file(self, folder: Path | None = None) -> None: ...


class Blank(QWidget):
    """Project start page. Recent files open only on request."""

    def __init__(self, pane: StartPageHost) -> None:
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


class ProjectFilesMixin:
    """Editor project actions and recovery, bound to the active pane."""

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

        self._setup_project_picker()

    def _setup_project_picker(self) -> None:
        self.projects = Combo(
            Qt.TextElideMode.ElideLeft
        )  # the end of a path says most
        self.projects.setPlaceholderText("Choose a project folder")
        self.projects.setAccessibleName("Project folder")
        self.browse = button("Browse…")
        self.browse.setToolTip("Choose a project folder")
        self.browse.setAccessibleName("Choose a project folder")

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
            self._restore_draft(draft, current)
            store.owned.add(path)
        store.ready(deferred)

    def _restore_draft(self, draft: Draft, current: FileEditor | None) -> None:
        path = draft.path
        # The old disk bytes are the save baseline. A newer external edit
        # must still trigger the usual overwrite question.
        self.open(path, draft.source)
        editor = self.editor_for(path)
        if current:
            editor.load(draft.source)
        editor._show(draft.text)
        editor.document().setModified(True)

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
