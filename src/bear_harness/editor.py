"""Editor pane wiring, layout, view preferences and proposed changes."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QMessageBox,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .editor_open import OpenFilesMixin
from .editor_project import RECENT_LIMIT as RECENT_LIMIT
from .editor_project import Blank as Blank
from .editor_project import ProjectFiles as ProjectFiles
from .editor_project import ProjectFilesMixin
from .editor_save import SaveFilesMixin
from .editor_search import SearchMixin
from .editor_views import KEEP as KEEP
from .editor_views import CodeView as CodeView
from .editor_views import DiffView as DiffView
from .editor_views import FileEditor as FileEditor
from .editor_views import Gutter as Gutter
from .menus import EditBar
from .preferences import settings
from .recovery import Recovery
from .tabs import Tabs
from .theme import S, badge, button, changed


class EditorPane(
    ProjectFilesMixin, OpenFilesMixin, SaveFilesMixin, SearchMixin, QWidget
):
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
        self._layout()
        changed(QApplication.instance()).connect(self._recolor)
        self.new_window()

    def _layout(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self.bar)
        self.loading = button("Cancel opening", self.cancel_opens)
        self.loading.hide()
        outer.addWidget(self.loading)
        outer.addWidget(self.splitter, 1)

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

    def warn(self, text: str) -> None:
        box = QMessageBox(
            QMessageBox.Icon.Warning, "Bear Harness", text, parent=self
        )
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.exec()

    # --- proposed changes

    def show_diff(
        self, path: Path, before: str, after: str, front: bool = True
    ) -> DiffView:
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
        if front:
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
