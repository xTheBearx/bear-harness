"""Route Git pane actions through selection, confirmation and write checks."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMenu

from .git_actions import (
    DISABLED,
    GROUPS,
    LOCAL,
    SECTIONS,
    SHORTCUTS,
    TITLES,
    Activity,
    Selection,
    command_states,
)
from .git_dialogs import DialogContext, GitDialog, prompt, show_output
from .theme import allow

OPEN = "Open Git first."
ALWAYS = {  # these do not depend on the repository
    "cancel": "Git is not running.",
    "output": DISABLED["output"],
}


class GitCommands:
    """Keep actions, menu items and dialogs bound to one command path."""

    def populate_menu(self, menu: QMenu):
        self.menu = menu
        for key in ("refresh", "filter", "sidebar", "output", "cancel"):
            menu.addAction(self.actions[key])
        menu.addSeparator()
        for name, commands in GROUPS.items():
            child = menu.addMenu(name)
            child.setToolTipsVisible(True)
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
        menu = QMenu(self, toolTipsVisible=True)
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

    def update_actions(self):
        state = Activity(
            active=self.active,
            busy=self.busy,
            writing=self.writing,
            host_busy=self.host.project_in_use,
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
        why = state.reason() or OPEN
        for control in (self.sections, self.tree, self.filter):
            allow(control, state.browsing, why)
        self.message.setEnabled(not self.writing)
        self.amend.setEnabled(
            bool(self.status.get("head")) and not operation and not self.writing
        )
        self.conflict.setEnabled(state.available and not self.busy)
        self.init_button.setVisible(state.can_init)
        self.clone_button.setVisible(state.can_init)
        self.open_button.setEnabled(not self.writing and not state.host_busy)
        if self.menu:
            self.resolve_menu.menuAction().setToolTip(
                "Select a file with a conflict in Git first."
            )
            self.resolve_menu.setEnabled(
                self.detail.currentWidget() is self.conflict and state.available
            )
        self._update_navigation(state, operation)

    def _update_navigation(self, state, operation):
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
        for key, action in self.actions.items():
            tip = TITLES[key]
            if action.isEnabled():
                action.setToolTip("")  # a menu shows its keys already
                if key in SHORTCUTS:
                    tip += f" ({SHORTCUTS[key]})"
            else:
                tip = ALWAYS.get(key) or reason or DISABLED.get(key, OPEN)
                action.setToolTip(tip)
            if key in self._buttons:
                self._buttons[key][0].setToolTip(tip)

    def dispatch(self, key):
        if key == "cancel":
            self._cancel_job()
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
            self._page(key)
        else:
            self._edit_or_run(key)

    def _edit_or_run(self, key):
        if key == "copy_hash" and self._selected:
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
            self._commit()
        elif key in ("stage", "unstage", "discard"):
            self._selected_files(key)
        elif key in ("stage_all", "unstage_all"):
            self._write(key.split("_")[0], pressed=key, all=True)
        elif key in ("skip", "abort"):
            self._confirm_step(key)
        elif key == "continue":
            self._write(key)
        elif not self.busy:
            context = DialogContext(
                self.status, self.data, self._selected or ("", "")
            )
            prompt(
                self, key, context, lambda fields: self._write(key, **fields)
            )

    def _commit(self):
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

    def _selected_files(self, key):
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

    def _confirm_step(self, key):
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

    def _confirm(self, title, text, run, paths=()):
        dialog = GitDialog(self, title, text, destructive=True)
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
        if self.busy or not self.repo or self.host.project_in_use:
            self._notice("Wait for the current operation to finish.", True)
            return
        if action != "resolve" and self.conflict.dirty():
            self._notice("Stage the conflict result or discard it first.", True)
            return
        if self._needs_save(action):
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
            key=pressed,
        )

    def _needs_save(self, action):
        editor = self.host.editor
        reads_files = action not in LOCAL or action in ("commit", "stage")
        return editor.saving or (
            reads_files and any(e.dirty for e in editor.editors())
        )
