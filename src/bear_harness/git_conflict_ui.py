"""Build the Qt controls shared by Git conflict navigation and staging."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QMenu,
    QPlainTextEdit,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from .theme import S, button, code_font, elided, label, panel, row

# What the two sides and the ways to settle them are called.
GIT_WORDS = {
    "ours": "Current",
    "theirs": "Incoming",
    "use_ours": "Use current",
    "use_theirs": "Use incoming",
    "manual": "Stage result",
    "manual_tip": "Write and stage the edited result",
    "file_tip": "Stage one complete version or delete this file",
    "file_ours": "Stage current file…",
    "file_theirs": "Stage incoming file…",
    "file_delete": "Stage deletion…",
    "file_mark": "Stage file on disk…",
    "ours_tip": "Git stage 2 (ours). During a rebase this is the new base.",
    "base_tip": "Git stage 1. The common ancestor before either change.",
    "theirs_tip": "Git stage 3 (theirs). During a rebase this is the "
    "replayed commit.",
    "done": "✓ No conflict markers. Review the result before staging.",
}


def _area(title: str, *, editable=False) -> QPlainTextEdit:
    area = QPlainTextEdit()
    area.setAccessibleName(title)
    area.setReadOnly(not editable)
    area.setFont(code_font())
    area.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    area.setTabChangesFocus(True)
    area.setTabStopDistance(area.fontMetrics().horizontalAdvance(" ") * 4)
    return area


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


class ConflictPanel(QWidget):
    """Build the pane, menu and shortcuts on the owning editor."""

    words = GIT_WORDS

    def _build_panel(self):
        header = self._make_header()
        self._build_sources()
        self._build_result()
        self.message = label()
        self.message.setWordWrap(True)
        self.footer = _bar(self.message, self.buttons["manual"])
        self.footer.layout().setStretch(0, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(S["gap"])
        layout.addWidget(header)
        layout.addWidget(self.split, 1)
        layout.addWidget(self.footer)

    def _build_result(self):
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

    def _make_header(self):
        self.commands: dict[str, QAction] = {}
        self.buttons = {}
        self._navigation()
        self._choices()
        self._whole_file_menu()
        self.more = button("Whole file ▾", self._show_menu)
        self.more.setToolTip(self.words["file_tip"])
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

    def _navigation(self):
        self._command(
            "previous",
            "Previous conflict",
            "Shift+F7",
            lambda: self._go(-1),
        )
        self._command("next", "Next conflict", "F7", lambda: self._go(1))

    def _choices(self):
        for n, (key, title) in enumerate(
            (
                ("ours", self.words["use_ours"]),
                ("theirs", self.words["use_theirs"]),
                ("both", "Use both"),
            ),
            1,
        ):
            self._command(
                key, title, f"Ctrl+Alt+{n}", lambda k=key: self._take(k)
            )
        self._command(
            "manual",
            self.words["manual"],
            "Ctrl+Alt+Return",
            lambda: self._stage("manual"),
        )

    def _whole_file_menu(self):
        self.whole = QMenu(self)
        self.whole.setToolTipsVisible(True)
        for key in ("ours", "theirs", "delete", "mark"):
            name = f"file_{key}"
            self._command(
                name, self.words[name], "", lambda k=key: self._stage(k)
            )
            self.whole.addAction(self.commands["file_" + key])

    def _build_sources(self):
        self.sources = {}
        self.sources_panel = QSplitter(Qt.Orientation.Horizontal)
        self.sources_panel.setChildrenCollapsible(False)
        for key in ("ours", "base", "theirs"):
            title = self.words.get(key, "Base")
            tip = self.words[f"{key}_tip"]
            area = self.sources[key] = _area(title)
            heading = label(title, heading=True)
            heading.setContentsMargins(S["gap"], 0, 0, 0)
            heading.setToolTip(tip)
            area.setAccessibleDescription(tip)
            self.sources_panel.addWidget(_column(heading, area))

    def _command(self, name, text, shortcut, callback):
        action = self.commands[name] = QAction(text, self)
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
            action.setShortcutContext(
                Qt.ShortcutContext.WidgetWithChildrenShortcut
            )
        action.triggered.connect(lambda _: callback())
        self.addAction(action)
        if shortcut:
            caption = {"previous": "Previous", "next": "Next"}.get(name, text)
            self.buttons[name] = button(
                caption, action.trigger, primary=name == "manual"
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
