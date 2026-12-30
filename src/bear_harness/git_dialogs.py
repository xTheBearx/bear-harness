"""Named, keyboard-accessible forms for Git commands."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QLineEdit,
    QPlainTextEdit,
    QVBoxLayout,
)

from .theme import Elided, S, button, code_font, label, row
from .ui import clean


class GitDialog(QDialog):
    """Collect all inputs before a background operation starts."""

    def __init__(self, parent, title: str, detail: str, accept: str, *, destructive=False):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setMinimumWidth(S["side-panel"] + S["card-min"])
        self.fields = {}
        self.required = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(*[S["dialog-margin"]] * 4)
        layout.setSpacing(S["gap"])
        if detail:
            why = label(clean(detail))
            why.setWordWrap(True)
            layout.addWidget(why)
        self.form = QFormLayout()
        self.form.setSpacing(S["gap"])
        layout.addLayout(self.form)
        self.apply = button(accept, self.accept, primary=not destructive)
        cancel = button("Cancel", self.reject)
        if destructive:
            cancel.setDefault(True)
            cancel.setFocus()
        else:
            self.apply.setDefault(True)
        layout.addLayout(row(None, self.apply, cancel))

    def field(self, key, title, value="", *, choices=None, optional=False, hint=""):
        if isinstance(value, bool):
            widget = QCheckBox(title)
            widget.setChecked(value)
            self.form.addRow("", widget)
        else:
            if choices is not None:
                widget = QComboBox()
                widget.setEditable(True)
                widget.setMaxVisibleItems(20)
                widget.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
                widget.setSizeAdjustPolicy(
                    QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
                )
                widget.addItems(choices)
                text = widget.lineEdit()
            else:
                text = widget = QLineEdit()
            text.setText(value)
            text.setPlaceholderText(hint)
            if not optional:
                self.required.append(text)
                text.textChanged.connect(self._validate)
            self.form.addRow(label(title, dim=True), widget)
        widget.setAccessibleName(title)
        self.fields[key] = widget
        self._validate()
        return self

    def _validate(self):
        valid = all(field.text().strip() or not field.isEnabled() for field in self.required)
        self.apply.setEnabled(valid)
        self.apply.setToolTip("" if valid else "Fill in the required fields first.")

    def values(self):
        result = {}
        for key, widget in self.fields.items():
            if isinstance(widget, QCheckBox):
                result[key] = widget.isChecked()
            elif isinstance(widget, QComboBox):
                result[key] = widget.currentText().strip()
            else:
                result[key] = widget.text().strip()
        return result

    def show_details(self, text: str):
        view = QPlainTextEdit(readOnly=True)
        view.setTabChangesFocus(True)
        view.setFont(code_font())
        view.setAccessibleName("Git details")
        view.setPlainText(clean(text))
        self.form.addRow(view)
        return self

    def submit(self, callback):
        self.accepted.connect(lambda: callback(self.values()))
        self.open()


def prompt(parent, action, title, status, lists, selected, submit):
    """Show a Git operation with selections offered as editable defaults."""
    branch = status.get("branch", "")
    branches = [i["name"] for i in lists["branches"]]
    local = [i["name"] for i in lists["branches"] if not i["remote"]]
    tags = [i["name"] for i in lists["tags"]]
    stashes = [i["name"] for i in lists["stashes"]]
    remotes = [i["name"] for i in lists["remotes"]]
    selected_kind, value = selected
    remote = value if selected_kind == "remotes" else ""
    if not remote:
        upstream = status["upstream"]
        remote = next((r for r in remotes if upstream.startswith(r + "/")), "")
        if not remote and remotes:
            remote = "origin" if "origin" in remotes else remotes[0]
    ref = value if selected_kind in ("branches", "tags", "history") else ""
    other = value if selected_kind == "branches" else ""
    verb = title.rstrip("…")
    notes = {
        "clone": f"Clone into the empty project folder\n{status['root']}",
        "init": f"Create a Git repository in\n{status['root']}",
        "branch_delete": "Delete the named local branch. Git will refuse an unmerged branch.",
        "remote_remove": "Remove this remote and its tracking branches from this repository.",
        "remote_set_url": "Change the address used to reach this remote.",
        "tag_delete": "Delete this tag from the local repository.",
        "stash_drop": "Permanently remove the selected saved changes from the stash list.",
        "stash_pop": "Apply these changes and remove the saved copy if successful.",
        "stash_save": "Save local changes in a stash and clear them from the working tree.",
        "merge": f"Merge the selected revision into {branch or 'HEAD'}.",
        "rebase": f"Replay {branch or 'HEAD'} on this revision. This rewrites history.",
        "cherry_pick": "Apply the selected commit to the current branch.",
        "revert": "Create a commit that reverses the selected commit.",
        "pull": f"Pull into {branch}. A blank branch uses the upstream if set.",
        "push": "Check the branch and destination before pushing.",
        "fetch": "Download updates. Leave Remote blank to fetch all.",
    }
    risky = action in ("branch_delete", "tag_delete", "remote_remove", "stash_drop", "rebase")
    d = GitDialog(parent, verb, notes.get(action, ""), verb, destructive=risky)
    if action == "init":
        d.field("branch", "Initial branch", "main")
    elif action == "clone":
        d.field("url", "Repository URL or path")
    elif action == "branch_create":
        d.field("name", "New branch").field(
            "start", "Start at", ref or "HEAD", choices=branches + tags
        )
        d.field("switch", "Switch to this branch", True)
    elif action.startswith("branch_"):
        choices = branches if action == "branch_switch" else local
        d.field("name", "Branch", other if other in choices else "", choices=choices)
        if action == "branch_rename":
            d.field("new_name", "New name")
    elif action == "tag_create":
        d.field("name", "New tag").field("ref", "Revision", ref or "HEAD", choices=branches)
        d.field("message", "Annotation", optional=True, hint="Leave blank for a lightweight tag")
    elif action == "tag_delete":
        d.field("name", "Tag", value if selected_kind == "tags" else "", choices=tags)
    elif action.startswith("remote_"):
        if action == "remote_add":
            d.field("name", "Remote", "origin" if "origin" not in remotes else "")
        else:
            d.field("name", "Remote", remote, choices=remotes)
        if action != "remote_remove":
            d.field("url", "Repository URL or path")
    elif action == "stash_save":
        d.field("message", "Description", optional=True)
        d.field("include_untracked", "Include untracked files", False)
    elif action.startswith("stash_"):
        stash = value if selected_kind == "stashes" else "stash@{0}"
        d.field("name", "Stash", stash, choices=stashes)
    elif action in ("pull", "push", "fetch"):
        d.field("remote", "Remote", remote, choices=remotes, optional=action == "fetch")
        address = Elided()
        d.form.addRow(label("Destination", dim=True), address)

        def show_destination(name):
            key = "push_url" if action == "push" else "url"
            urls = [r[key] for r in lists["remotes"] if r["name"] == name]
            address.setText(clean(", ".join(urls) or ("Check remote" if name else "All remotes")))

        d.fields["remote"].currentTextChanged.connect(show_destination)
        show_destination(remote)
        if action == "fetch":
            d.field("prune", "Remove obsolete remote-tracking branches", False)
        elif action == "pull":
            d.field("branch", "Remote branch", optional=True)
            d.field("rebase", "Rebase local commits instead of merging", False)
        else:
            d.field("branch", "Local branch", branch, choices=local)
            d.field("set_upstream", "Set upstream", not bool(status["upstream"]))
            d.field("tags", "Push all tags instead of the branch", False)
            d.fields["tags"].toggled.connect(d.fields["branch"].setDisabled)
            d.fields["tags"].toggled.connect(d.fields["set_upstream"].setDisabled)
            d.fields["tags"].toggled.connect(d._validate)
    elif action in ("merge", "rebase", "cherry_pick", "revert"):
        d.field("ref", "Revision", ref, choices=branches + tags)
    else:
        raise ValueError(action)
    d.submit(submit)
