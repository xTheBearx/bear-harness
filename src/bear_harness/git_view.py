"""Git view with background Git processes and patch generation."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QKeySequence,
)
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QCheckBox,
    QFrame,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .background import Task
from .git_actions import (
    DISABLED,
    GROUPS,
    LOCAL,
    ROW_ACTIONS,
    SECTIONS,
    SHORTCUTS,
    TITLES,
    Activity,
    Selection,
    command_states,
)
from .git_api import Repository
from .git_conflicts import ConflictEditor
from .git_dialogs import GitDialog, prompt, show_output
from .git_preview import GitPreview, read_preview
from .git_tree import GitTree
from .theme import (
    Combo,
    Elided,
    M,
    S,
    button,
    label,
    panel,
    refresh_state,
    row,
)
from .ui import clean

HISTORY_SIZE = 100


def snapshot(repo, history, offset):
    status = repo.run("status")
    data = {"status": status, "history": []}
    for name in ("branches", "tags", "remotes", "stashes"):
        data[name] = repo.run(name)[name] if status["is_repo"] else []
    if history and status["is_repo"]:
        commits = repo.run(
            "log", all_branches=True, limit=HISTORY_SIZE + 1, skip=offset
        )["commits"]
        data["history"] = commits[:HISTORY_SIZE]
        data["earlier"] = len(commits) > HISTORY_SIZE
    return data


def column(parent, pad=0, gap=0):
    layout = QVBoxLayout(parent)
    layout.setContentsMargins(pad, pad, pad, pad)
    layout.setSpacing(gap)
    return layout


class GitPane(QWidget):
    def __init__(self, host):
        super().__init__(objectName="centre")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.host = host
        self.repo = None
        self.project = None
        self.data = {}
        self.status = {}
        self.offset = 0
        self.mode = "changes"
        self.busy = ""
        self.writing = False
        self.active = False
        self._pending = False
        self._again = False
        self._job = None
        self._selected = None
        self._message = ""
        self._last_error = False
        self._closing = False
        self._keep_notice = False
        self._last_filter = ""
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
        self._build()
        self.conflict.result.textChanged.connect(self.update_actions)
        self.update_actions()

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
        return self.side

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

    def populate_menu(self, menu: QMenu):
        self.menu = menu
        for key in ("refresh", "filter", "sidebar", "output", "cancel"):
            menu.addAction(self.actions[key])
        menu.addSeparator()
        for name, commands in GROUPS.items():
            child = menu.addMenu(name)
            if name in SECTIONS:
                show = self.actions[name.lower()]
                show.setText(f"Show {name.lower()}")
                child.addAction(show)
                child.addSeparator()
            for key in commands:
                child.addAction(self.actions[key])
        self.resolve_menu = menu.addMenu("Resolve conflict")
        self.conflict.populate_menu(self.resolve_menu)
        menu.aboutToShow.connect(self.update_actions)
        self.update_actions()

    def _context(self, pos):
        item = self.tree.itemAt(pos)
        if not item or not item.data(0, Qt.ItemDataRole.UserRole):
            return
        if not item.isSelected():
            self.tree.setCurrentItem(item)
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        for key in GROUPS[self.mode.title()]:
            menu.addAction(self.actions[key])
        menu.popup(self.tree.viewport().mapToGlobal(pos))

    def _activate_row(self, item, _column):
        if not self.tree.key(item):
            return
        if self.mode == "changes" and self.tree.key(item)[0] != "conflict":
            self.dispatch("open")
        elif self.mode == "branches":
            self.dispatch("branch_switch")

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

    @property
    def items(self):
        return self.tree.items

    def _selection(self):
        keys = self.tree.keys()
        current = self.tree.key(self.tree.currentItem())
        next_key = current if current in keys else keys[0] if keys else None
        if self._selected != next_key:
            if not self._release_edit():
                self.tree.select_key(self._selected)
                return
            self._selected = next_key
            self.detail.setCurrentWidget(self.preview)
            self.preview.clear()
            self.caption.setText("")
            self._delay.start()
        self.update_actions()

    def _section(self, index):
        requested = SECTIONS[index].lower()
        if self.mode == requested:
            return
        if not self._release_edit():
            self.sections.setCurrentText(self.mode.title())
            return
        self.mode = requested
        with QSignalBlocker(self.filter):
            self.filter.clear()
        self._selected = None
        self._fold(False)
        self._render()
        if requested == "history" and not self.data.get("history"):
            self.refresh()

    def _filter(self, text):
        if not self._release_edit():
            with QSignalBlocker(self.filter):
                self.filter.setText(self._last_filter)
            return
        self._last_filter = text
        self._render()

    def _render(self):
        self._last_filter = self.filter.text()
        if not self.status.get("is_repo"):
            return
        self.branch.setText(
            clean(
                self.status["branch"] or ("Detached " + self.status["head"][:9])
            )
        )
        entries = self.status["entries"]
        staged = sum(
            e["index"] not in (" ", "?") and not e["conflict"] for e in entries
        )
        pending = sum(
            e["worktree"] != " " and not e["conflict"] for e in entries
        )
        upstream = self.status["upstream"]
        info = (
            f"{staged} staged  ·  {pending} unstaged"
            if entries
            else "Working tree clean"
        )
        self.summary.setText(
            clean(info + (f"  ·  Tracking {upstream}" if upstream else ""))
        )
        self._selected = self.tree.set_rows(
            self.mode, self.data, self._last_filter, self._selected
        )
        show = ROW_ACTIONS[self.mode]
        for name, control in self.row_buttons.items():
            control.setVisible(name in show)
        self.commit_box.setVisible(self.mode == "changes")
        self.update_actions()
        self._preview()

    # Only a single Git command is in flight. A fast sequence of selection
    # changes coalesces to the last preview, never a queue of stale diffs.
    def set_project(self, path):
        if self.project == path:
            return
        self._delay.stop()
        if self.repo and self.busy:
            self.repo.cancel()
        self._job = None
        self.busy = ""
        self.writing = False
        self._pending = self._again = False
        self._selected = None
        self.tree.reset_rows()
        self._fold(False)
        self._keep_notice = False
        self._spinner.stop()
        self.stop.hide()
        self.summary.setText("")
        self.project = path
        self.repo = Repository(path) if path else None
        self.data = {}
        self.status = {}
        self._message = ""
        self._last_error = False
        self._restore()
        self.message.clear()
        self.amend.setChecked(False)
        self.conflict.load({})
        self.preview.clear()
        self.detail.setCurrentWidget(self.preview)
        self.stack.setCurrentWidget(self.empty)
        self.start_title.setText(
            "Open Git to see the repository."
            if path
            else "Choose a project folder to use Git."
        )
        self.start_detail.setText("")
        self.note.setText("")
        self.operation_bar.hide()
        self.offset = 0
        with QSignalBlocker(self.filter):
            self.filter.clear()
        self.update_actions()
        if self.active:
            self.refresh()

    def activate(self, visible):
        if self.active == visible:
            return
        self.active = visible
        if visible and not self.conflict.dirty():
            self.refresh()
        self.update_actions()

    def _start(self, action, work, *, write=False, key=None, pressed=None):
        self._delay.stop()
        self.busy = action
        self.writing = write
        self._job = Task()
        self._cancel = False
        self._job_key = key
        self.update_actions()
        if action != "preview":
            if not self._keep_notice:
                self._restore()
                key = pressed or action
                if key in self._buttons:
                    self._button_feedback = self._buttons[key]
                    refresh_state(self._button_feedback[0], "busy")
            self.stop.show()
            self._frame = 0
            self._tick()
            self._spinner.start()
            refresh_state(self.note, "busy")
        self._job.start(work, self._finished)

    def _tick(self):
        sign = "◐◓◑◒"[self._frame % 4]
        self._frame += 1
        if self._button_feedback and not self._keep_notice:
            control, title = self._button_feedback
            control.setText(f"{sign} {title.rstrip('…')}…")
        self.note.setText(f"{sign} {TITLES[self.busy].rstrip('…')}…")

    def _restore(self):
        self._feedback.stop()
        if self._button_feedback:
            control, title = self._button_feedback
            control.setText(title)
            refresh_state(control, "")
            self._button_feedback = None

    def _notice(self, text, error=False):
        self._message = clean(text.strip())
        self._last_error = error
        self.note.setText(
            ("✕ " if error else "✓ ") + self._message.split("\n")[0]
        )
        refresh_state(self.note, "fail" if error else "pass")
        self.actions["output"].setEnabled(True)

    def _finished(self, result, error):
        if self._closing or self.sender() is not self._job:
            return
        action, key, write = self.busy, self._job_key, self.writing
        self.busy = ""
        self._job = None
        self.writing = False
        self._spinner.stop()
        self.stop.hide()
        if self._cancel and error == "Git operation cancelled.":
            self._cancelled(write)
            return
        self._finish_feedback(action, error)
        if action == "preview":
            if key == self._selected and not self._again:
                self._display(key, result, error)
        elif write:
            self._written(action, result, error)
        elif error:
            self._keep_notice = False
            self._notice(error, True)
            if not self.status:
                self.start_title.setText("Cannot open Git for this project.")
                self.start_detail.setText(clean(error))
        else:
            self._loaded(result)
        if self._again and not self.conflict.dirty():
            self._pending = self._again = False
            self.refresh(keep=self._keep_notice)
        elif self._pending and not self.busy:
            self._pending = False
            self._preview()
        self.update_actions()

    def _finish_feedback(self, action, error):
        if (
            self._button_feedback
            and action != "preview"
            and not self._keep_notice
        ):
            control, title = self._button_feedback
            control.setText("✕ Failed" if error else "✓ Done")
            refresh_state(control, "fail" if error else "pass")
            self._feedback.start()

    def _cancelled(self, write):
        self._restore()
        self._pending = self._again = self._keep_notice = False
        self._message = ""
        self.note.setText(clean(self.status.get("root", "")))
        refresh_state(self.note, "")
        if write:
            self.host.editor.refresh_files_async()
            self.refresh()
        self.update_actions()

    def _written(self, action, result, error):
        if not error:
            if action == "commit":
                self.message.clear()
                self.amend.setChecked(False)
            if action == "resolve":
                self.conflict.load({})
                self.detail.setCurrentWidget(self.preview)
        self._notice(
            error or result.get("message") or "Git command completed.",
            bool(error),
        )
        self.host.editor.refresh_files_async()
        if not self.conflict.dirty():
            self._again = True
            self._keep_notice = True

    def refresh(self, *, keep=False):
        if not self.project or self._closing or self.conflict.dirty():
            return
        if self.busy:
            self._again = True
            return
        self._pending = False
        self._keep_notice = keep
        if not keep:
            self._message = ""
        repo, history, offset = self.repo, self.mode == "history", self.offset
        self._start("refresh", lambda: snapshot(repo, history, offset))

    def _loaded(self, data):
        self.data = data
        self.status = status = data["status"]
        ready = status["is_repo"]
        self.stack.setCurrentWidget(self.split if ready else self.empty)
        self.start_title.setText("This folder is not a Git repository.")
        self.start_detail.setText(
            clean(status["root"])
            + "\nInitialize it, or clone into an empty folder."
        )
        conflicts = sum(e["conflict"] for e in status["entries"])
        operation = status["operation"]
        self.operation_bar.setVisible(bool(operation or conflicts))
        title = (
            f"{operation.capitalize()} in progress"
            if operation
            else "Resolve conflicts"
        )
        if conflicts:
            title += f"  ·  {conflicts} unresolved"
        self.operation.setText(title)
        refresh_state(self.operation, "warn")
        if not ready:
            self.summary.setText("")
        if self._keep_notice and not conflicts:
            self._fold(False)
        if self._keep_notice and self._message:
            self._notice(self._message, self._last_error)
        else:
            self.note.setText(clean(status["root"]))
            refresh_state(self.note, "")
        if conflicts and self._keep_notice:
            self._selected = None
            self.mode = "changes"
            with QSignalBlocker(self.sections), QSignalBlocker(self.filter):
                self.sections.setCurrentText("Changes")
                self.filter.clear()
        self._keep_notice = False
        self._render()
        if self.active:
            self.host._show_place()

    def _preview(self):
        if not self.repo or self._closing or self.conflict.dirty():
            return
        if self.busy:
            self._pending = True
            return
        self._pending = False
        self._delay.stop()
        self.detail.setCurrentWidget(self.preview)
        self.preview.clear()
        self.open_file.setVisible(
            self.mode == "changes" and bool(self._selected)
        )
        if not self._selected:
            self.caption.setText(self.mode.title())
            self.preview.show_empty(self.mode, self.filter.text())
            return
        key = self._selected
        kind, value = key
        record = self.tree.records[key]
        self.caption.setText(clean(f"{kind.title()}   ·   {value}"))
        if kind == "remotes":
            self.preview.show_remote(record)
            return
        repo = self.repo
        self._start("preview", lambda: read_preview(repo, key, record), key=key)

    def _display(self, key, result, error):
        if error:
            self.preview.setPlainText(clean(error))
        elif key[0] == "conflict":
            self.conflict.load(result)
            self.detail.setCurrentWidget(self.conflict)
            if self.width() < S["page-fit"] - S["rail"]:
                self._fold(True)
        else:
            self.preview.setPlainText(clean(result) or "No textual changes.")

    def update_actions(self):
        state = Activity(
            active=self.active,
            busy=self.busy,
            writing=self.writing,
            host_busy=self.host._busy,
            editing=self.conflict.dirty(),
            status=self.status,
        )
        selection = Selection(
            keys=self.tree.keys(),
            mode=self.mode,
            offset=self.offset,
            has_message=bool(self.message.toPlainText().strip()),
            amend=self.amend.isChecked(),
        )
        self._update_controls(state)
        for name, enabled in command_states(
            state, selection, self.data
        ).items():
            self.actions[name].setEnabled(enabled)
        self._update_tips(state.reason())

    def _update_controls(self, state):
        operation = self.status.get("operation")
        for control in (self.sections, self.tree, self.filter):
            control.setEnabled(state.browsing)
        self.message.setEnabled(not self.writing)
        self.amend.setEnabled(
            bool(self.status.get("head")) and not operation and not self.writing
        )
        self.conflict.setEnabled(state.available and not self.busy)
        self.init_button.setVisible(state.can_init)
        self.clone_button.setVisible(state.can_init)
        self.open_button.setEnabled(not self.writing and not state.host_busy)
        if self.menu:
            self.resolve_menu.setEnabled(
                self.detail.currentWidget() is self.conflict and state.available
            )
        self.actions["refresh"].setEnabled(
            self.active
            and bool(self.project)
            and not self.busy
            and not state.editing
        )
        self.actions["output"].setEnabled(bool(self._message))
        self.actions["cancel"].setEnabled(bool(self.busy))
        for name in ("sidebar", "filter", *(s.lower() for s in SECTIONS)):
            self.actions[name].setEnabled(state.browsing)
        for key in ("continue", "skip", "abort"):
            self._buttons[key][0].setVisible(
                bool(operation) and (key != "skip" or operation != "merge")
            )

    def _update_tips(self, reason):
        for key, (control, _) in self._buttons.items():
            if self.actions[key].isEnabled():
                tip = TITLES[key] + (
                    f" ({SHORTCUTS[key]})" if key in SHORTCUTS else ""
                )
            else:
                tip = reason or DISABLED.get(key, TITLES[key])
            control.setToolTip(tip)

    def dispatch(self, key):
        if key == "cancel":
            if self.repo and self.busy:
                self._cancel = True
                self.repo.cancel()
            return
        if not self.active:
            self.host.show_git()
        if key == "refresh":
            self.refresh()
        elif key == "filter":
            self._fold(False)
            self.filter.setFocus()
            self.filter.selectAll()
        elif key == "sidebar":
            self._fold(not self.side.isHidden())
        elif key == "output":
            show_output(self, self._message)
        elif key.title() in SECTIONS:
            self.sections.setCurrentText(key.title())
        elif key in ("more", "newer"):
            self.offset += HISTORY_SIZE if key == "more" else -HISTORY_SIZE
            self._selected = None
            self.refresh()
        elif key == "copy_hash" and self._selected:
            QApplication.clipboard().setText(self._selected[1])
        elif key == "open" and self._selected:
            path = Path(self.status["root"]) / self._selected[1]
            self.host.show_code()
            self.host.editor.open_async(path)
        elif key == "amend":
            self.sections.setCurrentText("Changes")
            self.amend.setChecked(True)
            self.message.setFocus()
        else:
            self._dispatch_command(key)

    def _dispatch_command(self, key):
        if key == "commit":

            def commit():
                self._write(
                    "commit",
                    message=self.message.toPlainText(),
                    amend=self.amend.isChecked(),
                )

            if self.amend.isChecked():
                self._confirm(
                    "Amend commit",
                    "Replace the last commit with the staged changes "
                    "and this message?",
                    commit,
                )
            else:
                commit()
        elif key in ("stage", "unstage", "discard"):
            paths = [path for _, path in self.tree.keys()]
            if key == "discard":
                self._confirm(
                    "Discard changes",
                    "Replace unstaged changes with the staged version? "
                    "This cannot be undone.",
                    lambda: self._write(key, paths=paths),
                    paths,
                )
            else:
                self._write(key, paths=paths)
        elif key in ("stage_all", "unstage_all"):
            self._write(key.split("_")[0], pressed=key, all=True)
        elif key in ("skip", "abort"):
            op = self.status.get("operation")
            what = (
                "Skip this commit and its changes"
                if key == "skip"
                else "Abort and lose the current conflict resolutions"
            )
            self._confirm(
                TITLES[key].rstrip("…"),
                f"{what} in this {op}?",
                lambda: self._write(key),
            )
        elif key == "continue":
            self._write(key)
        elif not self.busy:
            prompt(
                self,
                key,
                TITLES[key],
                self.status,
                self.data,
                self._selected or ("", ""),
                lambda fields: self._write(key, **fields),
            )

    def _confirm(self, title, text, run, paths=()):
        dialog = GitDialog(self, title, text, title, destructive=True)
        if paths:
            dialog.show_details("\n".join(paths))
        dialog.submit(lambda _: run())

    def _resolve(self, fields):
        choice = fields["choice"]
        if choice == "manual":
            self._write("resolve", **fields)
            return
        action = {
            "ours": "Use current",
            "theirs": "Use incoming",
            "mark": "Stage file on disk",
            "delete": "Stage deletion",
        }[choice]
        question = f"{action} for {fields['path']}? This will stage the result."
        if self.conflict.dirty():
            question += " Unsaved changes to the result will be lost."
        self._confirm(
            action, question, lambda: self._write("resolve", **fields)
        )

    def _write(self, action, *, pressed=None, **kwargs):
        if self.busy or not self.repo or self.host._busy:
            self._notice("Wait for the current operation to finish.", True)
            return
        if action != "resolve" and self.conflict.dirty():
            self._notice("Stage the conflict result or discard it first.", True)
            return
        editor = self.host.editor
        if (
            editor.saving
            or (action not in LOCAL or action in ("commit", "stage"))
            and any(e.dirty for e in editor.editors())
        ):
            self._notice(
                "Save your changes in Code before continuing with Git.", True
            )
            return
        if kwargs.get("tags"):
            kwargs.update(branch="", set_upstream=False)
        repo = self.repo
        self._start(
            action,
            lambda: repo.run(action, **kwargs),
            write=True,
            pressed=pressed,
        )

    def _release_edit(self):
        if not self.conflict.dirty():
            return True
        if not self._discard(
            "Your edited conflict result has not been staged. "
            "Discard the edits?"
        ):
            return False
        self.conflict.load({})
        return True

    def _discard(self, text):
        box = QMessageBox(self)
        box.setWindowTitle("Discard Git edits?")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text)
        discard = box.addButton(
            "Discard edits", QMessageBox.ButtonRole.DestructiveRole
        )
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is discard

    def may_leave_project(self):
        if self.writing:
            self._notice(
                "Wait for Git to finish or cancel the operation first.", True
            )
            return False
        if self.message.toPlainText().strip() or self.conflict.dirty():
            return self._discard(
                "Discard the draft commit message or any unstaged "
                "conflict edits in the Git view?"
            )
        return True

    def shutdown(self):
        self._closing = True
        self._spinner.stop()
        self._delay.stop()
        if self.repo and self.busy:
            self.repo.cancel()
