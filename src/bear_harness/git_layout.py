"""Build the Git toolbar, repository views and source panes."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QBoxLayout,
    QCheckBox,
    QFrame,
    QLineEdit,
    QPlainTextEdit,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .git_actions import ROW_ACTIONS, SECTIONS, SHORTCUTS, TITLES
from .git_conflicts import ConflictEditor
from .git_preview import GitPreview
from .git_tree import GitTree
from .theme import Combo, Elided, M, S, button, label, panel, row


def column(parent, pad=0, gap=0):
    layout = QVBoxLayout(parent)
    layout.setContentsMargins(pad, pad, pad, pad)
    layout.setSpacing(gap)
    return layout


class GitLayout(QWidget):
    """Own the Git widgets and connect them to the pane's event handlers."""

    def _build_actions(self):
        self._buttons = {}
        self.actions = {}
        for key, title in TITLES.items():
            action = QAction(title, self)
            if key in SHORTCUTS:
                action.setShortcut(QKeySequence(SHORTCUTS[key]))
                action.setShortcutContext(
                    Qt.ShortcutContext.WidgetWithChildrenShortcut
                )
                self.addAction(action)
            action.triggered.connect(lambda _=False, k=key: self.dispatch(k))
            self.actions[key] = action
        self.menu = None

    def _btn(self, key, title=None, *, primary=False):
        act = self.actions[key]
        control = button(title or act.text(), act.trigger, primary=primary)
        control.setToolTip(
            act.text() + (f" ({SHORTCUTS[key]})" if key in SHORTCUTS else "")
        )
        control.setAccessibleName(act.text())
        act.enabledChanged.connect(control.setEnabled)
        self._buttons[key] = (control, control.text())
        return control

    def _build(self):
        layout = column(self)
        self._build_toolbar(layout)
        self._build_operations(layout)
        self.stack = QStackedWidget()
        self._build_empty()
        self._build_splitter()
        layout.addWidget(self.stack, 1)
        self._build_feedback(layout)

    def _build_toolbar(self, layout):
        self.sections = Combo()
        self.sections.setAccessibleName("Git section")
        self.sections.addItems(SECTIONS)
        self.sections.setToolTip(
            "Choose changes, history, branches, tags, stashes or remotes"
        )
        self.summary = Elided(dim=True)
        self.sections.currentIndexChanged.connect(self._section)
        self.hide_list = self._btn("sidebar", "‹")
        self.hide_list.setFixedWidth(S["bar-button"])
        self.refresh_button = self._btn("refresh")
        self.stop = self._btn("cancel", "Cancel")
        self.stop.hide()
        self.toolbar = row(
            row(self.hide_list, label("Show"), self.sections),
            self.summary,
            row(
                self.refresh_button,
                self._btn("fetch"),
                self._btn("pull"),
                self._btn("push", primary=True),
                self.stop,
            ),
            margins=(S["gap"], S["field-pad"], S["gap"], S["field-pad"]),
        )
        self.toolbar.setStretch(1, 1)
        layout.addWidget(panel("strip", self.toolbar))

    def _build_operations(self, layout):
        self.operation = Elided()
        self.operation_bar = panel(
            "strip",
            row(
                self.operation,
                self._btn("continue"),
                self._btn("skip", "Skip…"),
                self._btn("abort"),
                margins=(S["gap"], S["field-pad"], S["gap"], S["field-pad"]),
            ),
        )
        self.operation_bar.layout().setStretch(0, 1)
        self.operation_bar.hide()
        layout.addWidget(self.operation_bar)

    def _build_empty(self):
        self.empty = QWidget()
        start = column(self.empty, S["gap-group"], S["gap"])
        start.addStretch()
        self.start_title = label(
            "Choose a project folder to use Git.", strong=True
        )
        self.start_detail = label(dim=True)
        for text in (self.start_title, self.start_detail):
            text.setWordWrap(True)
            text.setAlignment(Qt.AlignmentFlag.AlignCenter)
            start.addWidget(text)
        self.open_button = button("Open project…", self.host.browse_project)
        self.init_button = self._btn("init")
        self.clone_button = self._btn("clone", primary=True)
        start.addLayout(
            row(
                None,
                self.open_button,
                self.init_button,
                self.clone_button,
                None,
            )
        )
        start.addStretch()
        self.stack.addWidget(self.empty)

    def _build_splitter(self):
        self.split = QSplitter()
        self.split.setHandleWidth(S["splitter"])
        self.split.setChildrenCollapsible(False)
        self.split.addWidget(self._make_list())
        self.split.addWidget(self._make_detail())
        self.split.setStretchFactor(1, 1)
        width = max(
            S["card-min"],
            min(
                self.host.saved.value("git/width", S["side-panel"], type=int),
                S["page-fit"],
            ),
        )
        self.split.setSizes(
            [width, S["page-fit"] - min(width, S["side-panel"])]
        )
        self.split.splitterMoved.connect(self._moved)
        self.stack.addWidget(self.split)

    def _build_feedback(self, layout):
        self.note = Elided("Git", dim=True)
        self.details = self._btn("output", "Output…")
        feedback = row(
            self.note,
            self.details,
            margins=(S["gap"], S["field-pad"], S["gap"], S["field-pad"]),
        )
        feedback.setStretch(0, 1)
        layout.addWidget(panel("strip", feedback))
        self._feedback = QTimer(self, singleShot=True, interval=M["outcome-ms"])
        self._feedback.timeout.connect(self._restore)
        self._button_feedback = None
        self._spinner = QTimer(self, interval=M["spinner-frame-ms"])
        self._spinner.timeout.connect(self._tick)
        self._delay = QTimer(
            self, singleShot=True, interval=M["spinner-frame-ms"]
        )
        self._delay.timeout.connect(self._preview)

    def _make_list(self):
        self.side = QFrame(objectName="gitSide")
        self.side.setMinimumWidth(S["side-panel-media"] - S["rail"])
        self.side.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding
        )
        box = column(self.side, S["gap"], S["gap"])
        self.branch = Elided(filename=True)
        self.switch = self._btn("branch_switch", "Switch…")
        heading = row(self.branch, self.switch)
        heading.setStretch(0, 1)
        box.addLayout(heading)
        self.filter = QLineEdit(placeholderText="Filter list  (Ctrl+F)")
        self.filter.setClearButtonEnabled(True)
        self.filter.setAccessibleName("Filter Git list")
        self.filter.textChanged.connect(self._filter)
        box.addWidget(self.filter)
        self.tree = GitTree()
        self.tree.customContextMenuRequested.connect(self._context)
        self.tree.itemSelectionChanged.connect(self._selection)
        self.tree.itemActivated.connect(self._activate_row)
        box.addWidget(self.tree, 1)
        self._build_rows(box)
        self._build_commit(box)
        return self.side

    def _build_rows(self, box):
        self.list_tools = QWidget()
        self.list_row = row()
        self.list_tools.setLayout(self.list_row)
        self.row_buttons = {}
        for commands in ROW_ACTIONS.values():
            for key, title in commands.items():
                control = self._btn(key, title)
                self.list_row.addWidget(control)
                self.row_buttons[key] = control
        self.list_row.addStretch(1)
        box.addWidget(self.list_tools)

    def _build_commit(self, box):
        self.commit_box = QWidget()
        commit = column(self.commit_box, gap=S["gap"])
        self.message = QPlainTextEdit(
            objectName="detail", placeholderText="Commit message"
        )
        self.message.setAccessibleName("Commit message")
        self.message.setTabChangesFocus(True)
        self.message.setFixedHeight(S["list-row"] * 3)
        self.message.textChanged.connect(self.update_actions)
        commit.addWidget(self.message)
        self.amend = QCheckBox("Amend last commit")
        self.amend.toggled.connect(self.update_actions)
        self.commit_button = self._btn("commit", "Commit", primary=True)
        commit.addLayout(row(self.amend, None, self.commit_button))
        box.addWidget(self.commit_box)

    def _make_detail(self):
        self.right = QWidget()
        self.right.setMinimumWidth(S["card-min"])
        self.right.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding
        )
        layout = column(self.right)
        self.caption = Elided()
        self.open_file = self._btn("open", "Open in Code")
        title = row(
            self.caption,
            self.open_file,
            margins=(S["gap-group"], S["field-pad"], S["gap"], S["field-pad"]),
        )
        title.setStretch(0, 1)
        layout.addWidget(panel("strip", title))
        self.preview = GitPreview()
        self.conflict = ConflictEditor()
        self.conflict.resolve.connect(self._resolve)
        self.detail = QStackedWidget()
        self.detail.addWidget(self.preview)
        self.detail.addWidget(self.conflict)
        layout.addWidget(self.detail, 1)
        return self.right

    def resizeEvent(self, event):
        super().resizeEvent(event)
        narrow = event.size().width() < S["page-fit"] - S["rail"]
        self.toolbar.setDirection(
            QBoxLayout.Direction.TopToBottom
            if self.width() < S["page-fit"] - S["side-panel"]
            else QBoxLayout.Direction.LeftToRight
        )
        if (
            self.detail.currentWidget() is self.conflict
            and narrow
            and not self.side.isHidden()
        ):
            self._fold(True)

    def _moved(self, *_):
        if not self.side.isHidden():
            self.host.saved.setValue("git/width", self.split.sizes()[0])

    def _fold(self, folded):
        self.side.setVisible(not folded)
        self.hide_list.setText("›" if folded else "‹")
