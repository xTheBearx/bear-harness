"""The icons, and the menus and buttons above the code."""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache
from typing import NamedTuple

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QAction, QIcon, QKeySequence, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QMenu,
    QMenuBar,
    QSizePolicy,
    QToolBar,
    QToolButton,
    QWidget,
)

from .theme import C, S, changed, label, row

# Scale the original paths to the 16 px icon grid, including the stroke.
ICONS = {
    "new": "M13 3H6v18h12V8zM13 3v5h5M12 11.5v6M9 14.5h6",
    "save": "M4 4h13l3 3v13H4zM8 4v5h7V4M7 20v-7h10v7",
    "undo": "M8 5L4 9l4 4M4 9h10a5.5 5.5 0 0 1 0 11h-4",
    "redo": "M16 5l4 4-4 4M20 9H10a5.5 5.5 0 0 0 0 11h4",
    "cut": "M7 4l9.5 12M17 4L7.5 16M6 21a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z"
    "M18 21a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z",
    "copy": "M9 8h11v13H9zM16 8V3H4v13h5",
    "paste": "M8 5H5v16h14V5h-3M8 3h8v4H8zM9 12h6M9 16h6",
    "find": "M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13zM15.5 15.500L21 21",
    "replace": "M4 8h13M14 4l4 4-4 4M20 16H7M10 12l-4 4 4 4",
    "indent": "M4 5h16M12 10h8M12 14h8M4 19h16M4 9l4 3-4 3",
    "unindent": "M4 5h16M12 10h8M12 14h8M4 19h16M8 9l-4 3 4 3",
    "comment": "M4 5h16v11h-9l-4 4v-4H4zM8 9h8M8 12h5",
    "agents": "M8 11a3.500 3.500 0 1 0 0-7a3.500 3.500 0 1 0 0 7"
    "M2 20c0-8 12-8 12 0M16 4.500a3.500 3.500 0 0 1 0 6.500M17 14c3 .5 5 3 5 6",
    "code": "M7 6l-6 6 6 6M17 6l6 6-6 6M14 3l-4 18",
    "browser": "M2 4h20v16H2zM2 9h20M6 6.5h.4M10 6.5h.4",
    "git": "M6 3a2 2 0 1 0 0 4a2 2 0 1 0 0-4M6 7v10"
    "M6 17a2 2 0 1 0 0 4a2 2 0 1 0 0-4"
    "M18 3a2 2 0 1 0 0 4a2 2 0 1 0 0-4M18 7c0 8-12 3-12 10",
    "debug": "M5 2h10l4 4v16H5zM15 2v5h4M8 11h8M8 15h8M8 19h4",
    "forward": "M14 5l7 7-7 7M21 12H3",
    "back": "M10 5l-7 7 7 7M3 12h18",
    "reload": "M20 12a8 8 0 1 1-2.500-5.800M20 3v5h-5",
    "more": "M6 5l7 7-7 7M13 5l7 7-7 7",
    "wrap": "M4 5h16M4 12h13a3.5 3.5 0 0 1 0 7h-5M15 16l-3 3 3 3M4 19h4",
}


def icon(name: str, *, color_key: str = "text") -> QIcon:
    return _render_icon(name, C[color_key], C["disabled"])


@lru_cache(maxsize=128)
def _render_icon(name: str, normal: str, disabled: str) -> QIcon:
    out = QIcon()
    for mode, color in (
        (QIcon.Mode.Normal, normal),
        (QIcon.Mode.Disabled, disabled),
    ):
        for scale in (1, 2, 3):
            pixmap = QPixmap(S["icon-view"] * scale, S["icon-view"] * scale)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            QSvgRenderer(
                QByteArray(
                    f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 '
                    f'24 24"><path '
                    f'd="{ICONS[name]}" fill="none" stroke="{color}" '
                    f'stroke-width="{S["icon-line"] * 24 / S["icon"]}" '
                    'stroke-linecap="round" '
                    'stroke-linejoin="round"/></svg>'.encode()
                )
            ).render(painter)
            painter.end()
            pixmap.setDevicePixelRatio(scale)
            out.addPixmap(pixmap, mode)
    return out


OWN_KEYS = {"undo", "redo", "cut", "copy", "paste", "all"}
BUTTONS = (
    "new save - undo redo - cut copy paste - find replace - indent "
    "unindent comment - wrap"
).split()
RIGHT_CLICK = (
    "undo redo - cut copy paste all - comment indent unindent - duplicate "
    "up down delete - "
    "find goto - ask"
).split()

REASONS = {
    "project": "Open a project folder first.",
    "tab": "Open a file or a proposed change first.",
    "file": "Select an editable file first.",
    "closable": "There is no file to close.",
    "unsaved": "There are no changes to save in this file.",
    "any unsaved": "There are no changes to save.",
    "undo": "There is nothing to undo.",
    "redo": "There is nothing to redo.",
    "selected": "Select some text first.",
    "selected in file": "Select some text in an editable file first.",
    "comments": "Open a file that supports comments.",
}


class Entry(NamedTuple):
    name: str
    text: str
    keys: str
    act: Callable[[], object]
    needs: str  # what must be true for it to be of use; see EditBar.refresh


def _file_entries(pane) -> tuple[Entry | None, ...]:
    save = pane.save_async if pane.interactive else pane.save
    save_all = pane.save_all_async if pane.interactive else pane.save_all
    return (
        Entry("new", "New file...", "Ctrl+N", pane.new_file, "project"),
        Entry(
            "folder",
            "New folder...",
            "",
            pane.new_folder,
            "project",
        ),
        None,
        Entry("save", "Save", "Ctrl+S", save, "unsaved"),
        Entry(
            "save_all",
            "Save all",
            "Ctrl+Shift+S",
            save_all,
            "any unsaved",
        ),
        None,
        Entry("close", "Close", "Ctrl+W", pane.close_page, "closable"),
    )


def _edit_entries(pane) -> tuple[Entry | None, ...]:
    on = pane.on
    return (
        Entry("undo", "Undo", "Ctrl+Z", on("undo"), "undo"),
        Entry("redo", "Redo", "Ctrl+Y", on("redo"), "redo"),
        None,
        Entry("cut", "Cut", "Ctrl+X", on("cut"), "selected in file"),
        Entry("copy", "Copy", "Ctrl+C", on("copy"), "selected"),
        Entry("paste", "Paste", "Ctrl+V", on("paste"), "file"),
        Entry("all", "Select all", "Ctrl+A", on("selectAll"), "tab"),
        None,
        Entry(
            "wrap",
            "Wrap long lines",
            "Alt+Z",
            pane.toggle_wrap,
            "tab",
        ),
        None,
        Entry(
            "ask",
            "Ask the assistant about this",
            "Ctrl+L",
            pane.ask_about,
            "file",
        ),
    )


def _search_entries(pane) -> tuple[Entry | None, ...]:
    return (
        Entry("find", "Find...", "Ctrl+F", pane.show_find, "tab"),
        Entry(
            "replace",
            "Replace...",
            "Ctrl+H",
            pane.show_replace,
            "file",
        ),
        Entry("next", "Find next", "F3", pane.find, "tab"),
        Entry(
            "previous",
            "Find previous",
            "Shift+F3",
            pane.find_back,
            "tab",
        ),
        None,
        Entry(
            "goto",
            "Go to line...",
            "Ctrl+G",
            pane.go_to_line,
            "tab",
        ),
    )


def _line_entries(pane) -> tuple[Entry | None, ...]:
    on = pane.on
    return (
        Entry("indent", "Indent", "Ctrl+]", on("indent"), "file"),
        Entry("unindent", "Unindent", "Ctrl+[", on("unindent"), "file"),
        Entry(
            "comment",
            "Comment or uncomment",
            "Ctrl+/",
            on("toggle_comment"),
            "comments",
        ),
        None,
        *_move_entries(on),
    )


def _move_entries(on) -> tuple[Entry, ...]:
    return (
        Entry(
            "duplicate",
            "Duplicate",
            "Ctrl+D",
            on("duplicate_lines"),
            "file",
        ),
        Entry("up", "Move up", "Alt+Up", on("move_lines_up"), "file"),
        Entry(
            "down",
            "Move down",
            "Alt+Down",
            on("move_lines_down"),
            "file",
        ),
        Entry(
            "delete",
            "Delete lines",
            "Ctrl+Shift+K",
            on("delete_lines"),
            "file",
        ),
    )


class EditBar(QFrame):
    """The menus and buttons. The same actions are in the menu of a right
    click."""

    def __init__(self, pane: QWidget) -> None:
        super().__init__(objectName="strip")
        self.pane = pane
        self.actions_: dict[str, QAction] = {}
        self.needs: dict[str, str] = {}
        self._menus(pane)
        self._toolbar()
        self.setLayout(
            row(
                self.menus,
                self.buttons,
                label("Project", dim=True),
                pane.projects,
                pane.browse,
                margins=(S["gap"], S["field-pad"], S["gap"], S["field-pad"]),
            )
        )
        self.layout().setStretch(1, 1)
        self.refresh()

    def _menus(self, pane):
        self.menus = QMenuBar()
        self.menus.setNativeMenuBar(False)
        self.menus.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred
        )
        for title, entries in (
            ("&File", _file_entries(pane)),
            ("&Edit", _edit_entries(pane)),
            ("&Search", _search_entries(pane)),
            ("&Lines", _line_entries(pane)),
        ):
            menu = self.menus.addMenu(title)
            for entry in entries:
                if entry:
                    menu.addAction(self._action(entry))
                else:
                    menu.addSeparator()
        self.actions_["wrap"].setCheckable(True)

    def _toolbar(self):
        self.buttons = QToolBar()
        self.buttons.setIconSize(QSize(S["icon-bar"], S["icon-bar"]))
        for name in BUTTONS:
            if name == "-":
                self.buttons.addSeparator()
            else:
                self.buttons.addAction(self.actions_[name])
        more = self.buttons.findChild(QToolButton, "qt_toolbar_ext_button")
        more.setToolTip("More commands")
        more.setAccessibleName("More commands")
        self._recolor()
        changed(QApplication.instance()).connect(self._recolor)
        more.setIconSize(QSize(S["icon-bar"], S["icon-bar"]))

    def _recolor(self) -> None:
        for name in BUTTONS:
            if name != "-":
                self.actions_[name].setIcon(icon(name))
        self.buttons.findChild(QToolButton, "qt_toolbar_ext_button").setIcon(
            icon("more")
        )

    def _action(self, entry: Entry) -> QAction:
        action = QAction(entry.text.replace("...", "…"), self)
        action.triggered.connect(lambda *_: entry.act())
        action.setIconVisibleInMenu(False)
        name = entry.text.rstrip(".")
        action.setToolTip(f"{name} ({entry.keys})" if entry.keys else name)
        action.setProperty("tip", action.toolTip())
        if entry.keys:
            action.setShortcut(QKeySequence(entry.keys))
        if entry.name in OWN_KEYS:  # the keys are only shown
            action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        else:
            action.setShortcutContext(
                Qt.ShortcutContext.WidgetWithChildrenShortcut
            )
            self.pane.addAction(action)
        self.actions_[entry.name], self.needs[entry.name] = action, entry.needs
        return action

    def _availability(self) -> dict[str, bool]:
        pane, tab, file = self.pane, self.pane.view(), self.pane.current()
        selected = bool(tab and tab.textCursor().hasSelection())
        return {
            "project": pane.root is not None,
            "tab": tab is not None,
            "file": file is not None,
            "closable": pane.can_close(),
            "unsaved": not pane.saving and bool(file and file.dirty),
            "any unsaved": not pane.saving
            and any(e.dirty for e in pane.editors()),
            "undo": bool(file and file.document().isUndoAvailable()),
            "redo": bool(file and file.document().isRedoAvailable()),
            "selected": selected,
            "selected in file": bool(file and selected),
            "comments": bool(file and file.language.comment),
        }

    def refresh(self) -> None:
        """Grey out what cannot be done now."""
        can = self._availability()
        for name, action in self.actions_.items():
            need = self.needs[name]
            active = self.menus.isEnabled() and can[need]
            action.setEnabled(active)
            action.setToolTip(
                action.property("tip") if active else REASONS[need]
            )

    def right_click_menu(self) -> QMenu:
        menu = QMenu(self)
        for name in RIGHT_CLICK:
            if name == "-":
                menu.addSeparator()
            else:
                menu.addAction(self.actions_[name])
        return menu
