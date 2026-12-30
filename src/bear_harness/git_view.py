"""Git view with background Git processes and patch generation."""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QMessageBox

from .git_actions import ROW_ACTIONS, SECTIONS
from .git_api import Repository
from .git_commands import GitCommands
from .git_jobs import GitJobs
from .git_layout import GitLayout
from .git_layout import column as column
from .theme import refresh_state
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


class GitPane(GitLayout, GitCommands, GitJobs):
    """Control the active project, selection and current Git snapshot."""

    def __init__(self, host):
        super().__init__(objectName="centre")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.host = host
        self._initialize()
        self._build_actions()
        self._build()
        self.conflict.result.textChanged.connect(self.update_actions)
        self.update_actions()

    def _initialize(self):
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
        self._render_summary()
        self._selected = self.tree.set_rows(
            self.mode, self.data, self._last_filter, self._selected
        )
        show = ROW_ACTIONS[self.mode]
        for name, control in self.row_buttons.items():
            control.setVisible(name in show)
        self.commit_box.setVisible(self.mode == "changes")
        self.update_actions()
        self._preview()

    def _render_summary(self):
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

    # Only a single Git command is in flight. A fast sequence of selection
    # changes coalesces to the last preview, never a queue of stale diffs.
    def set_project(self, path):
        if self.project == path:
            return
        self._reset_jobs()
        self._selected = None
        self.tree.reset_rows()
        self._fold(False)
        self.summary.setText("")
        self.project = path
        self.repo = Repository(path) if path else None
        self.data = {}
        self.status = {}
        self._message = ""
        self._last_error = False
        self._restore()
        self._clear_controls(path)
        self.update_actions()
        if self.active:
            self.refresh()

    def _clear_controls(self, path):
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

    def activate(self, visible):
        if self.active == visible:
            return
        self.active = visible
        if visible and not self.conflict.dirty():
            self.refresh()
        self.update_actions()

    def _page(self, key):
        self.offset += HISTORY_SIZE if key == "more" else -HISTORY_SIZE
        self._selected = None
        self.refresh()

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
        self._render_operation(status, conflicts)
        if not ready:
            self.summary.setText("")
        self._render_notice(status, conflicts)
        self._keep_notice = False
        self._render()
        if self.active:
            self.host._show_place()

    def _render_operation(self, status, conflicts):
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

    def _render_notice(self, status, conflicts):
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
