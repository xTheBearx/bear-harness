"""Named, keyboard-accessible forms for Git commands."""

from __future__ import annotations

from dataclasses import dataclass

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

from .git_actions import TITLES
from .theme import Elided, S, button, code_font, label, row
from .ui import clean


@dataclass(frozen=True)
class DialogContext:
    """Selected Git item and the repository state offered for completion."""

    status: dict
    lists: dict
    selected: tuple[str, str]

    @property
    def local(self):
        return [i["name"] for i in self.lists["branches"] if not i["remote"]]

    @property
    def branches(self):
        return [i["name"] for i in self.lists["branches"]]

    @property
    def tags(self):
        return [i["name"] for i in self.lists["tags"]]


@dataclass(frozen=True)
class Input:
    """Editable text defaults, completion choices and requirement hints."""

    choices: list[str] | None = None
    optional: bool = False
    hint: str = ""


def _text_field(choices):
    if choices is None:
        widget = QLineEdit()
        return widget, widget
    widget = QComboBox()
    widget.setEditable(True)
    widget.setMaxVisibleItems(20)
    widget.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    policy = QComboBox.SizeAdjustPolicy
    widget.setSizeAdjustPolicy(policy.AdjustToMinimumContentsLengthWithIcon)
    widget.addItems(choices)
    return widget, widget.lineEdit()


class GitDialog(QDialog):
    """Collect all inputs before a background operation starts."""

    def __init__(self, parent, title: str, detail: str, *, destructive=False):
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
        self.apply = button(title, self.accept, primary=not destructive)
        cancel = button("Cancel", self.reject)
        if destructive:
            cancel.setDefault(True)
            cancel.setFocus()
        else:
            self.apply.setDefault(True)
        layout.addLayout(row(None, self.apply, cancel))

    def field(self, key, title, value="", options: Input = Input()):
        if isinstance(value, bool):
            widget = QCheckBox(title)
            widget.setChecked(value)
            self.form.addRow("", widget)
        else:
            widget, text = _text_field(options.choices)
            text.setText(value)
            text.setPlaceholderText(options.hint)
            if not options.optional:
                self.required.append(text)
                text.textChanged.connect(self._validate)
            self.form.addRow(label(title, dim=True), widget)
        widget.setAccessibleName(title)
        self.fields[key] = widget
        self._validate()
        return self

    def _validate(self):
        valid = all(
            field.text().strip() or not field.isEnabled()
            for field in self.required
        )
        self.apply.setEnabled(valid)
        self.apply.setToolTip(
            "" if valid else "Fill in the required fields first."
        )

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


_NOTES = {
    "branch_delete": (
        "Delete the named local branch. Git will refuse an unmerged branch."
    ),
    "remote_remove": (
        "Remove this remote and its tracking branches from this repository."
    ),
    "remote_set_url": "Change the address used to reach this remote.",
    "tag_delete": "Delete this tag from the local repository.",
    "stash_drop": (
        "Permanently remove the selected saved changes from the stash list."
    ),
    "stash_pop": (
        "Apply these changes and remove the saved copy if successful."
    ),
    "stash_save": (
        "Save local changes in a stash and clear them from the working tree."
    ),
    "cherry_pick": "Apply the selected commit to the current branch.",
    "revert": "Create a commit that reverses the selected commit.",
    "push": "Check the branch and destination before pushing.",
    "fetch": "Download updates. Leave Remote blank to fetch all.",
}


def _dialog(parent, action, status):
    verb = TITLES[action].rstrip("…")
    branch = status.get("branch", "")
    notes = _NOTES | {
        "clone": f"Clone into the empty project folder\n{status['root']}",
        "init": f"Create a Git repository in\n{status['root']}",
        "merge": f"Merge the selected revision into {branch or 'HEAD'}.",
        "rebase": (
            f"Replay {branch or 'HEAD'} on this revision. This "
            "rewrites history."
        ),
        "pull": f"Pull into {branch}. A blank branch uses the upstream if set.",
    }
    risky = action in (
        "branch_delete",
        "tag_delete",
        "remote_remove",
        "stash_drop",
        "rebase",
    )
    return GitDialog(parent, verb, notes.get(action, ""), destructive=risky)


def _remote_name(selected, upstream, names):
    kind, value = selected
    if kind == "remotes" and value:
        return value
    for name in names:
        if upstream.startswith(name + "/"):
            return name
    if "origin" in names:
        return "origin"
    return names[0] if names else ""


def _revision_fields(d, action, context):
    selected_kind, value = context.selected
    ref = value if selected_kind in ("branches", "tags", "history") else ""
    choices = context.branches + context.tags
    if action == "branch_create":
        d.field("name", "New branch").field(
            "start", "Start at", ref or "HEAD", Input(choices)
        )
        d.field("switch", "Switch to this branch", True)
    elif action.startswith("branch_"):
        _branch_fields(d, action, context)
    elif action == "tag_create":
        d.field("name", "New tag").field(
            "ref", "Revision", ref or "HEAD", Input(context.branches)
        )
        annotation = Input(
            optional=True, hint="Leave blank for a lightweight tag"
        )
        d.field("message", "Annotation", options=annotation)
    elif action == "tag_delete":
        name = value if selected_kind == "tags" else ""
        d.field("name", "Tag", name, Input(context.tags))
    elif action in ("merge", "rebase", "cherry_pick", "revert"):
        d.field("ref", "Revision", ref, Input(choices))
    else:
        raise ValueError(action)


def _branch_fields(d, action, context):
    kind, value = context.selected
    choices = context.branches if action == "branch_switch" else context.local
    selected = value if kind == "branches" and value in choices else ""
    d.field("name", "Branch", selected, Input(choices))
    if action == "branch_rename":
        d.field("new_name", "New name")


def _remote_fields(d, action, remote, remotes):
    if action == "remote_add":
        d.field("name", "Remote", "origin" if "origin" not in remotes else "")
    else:
        d.field("name", "Remote", remote, Input(remotes))
    if action != "remote_remove":
        d.field("url", "Repository URL or path")


def _network_fields(d, action, context):
    status, lists = context.status, context.lists
    remotes = [r["name"] for r in lists["remotes"]]
    remote = _remote_name(context.selected, status["upstream"], remotes)
    if action.startswith("remote_"):
        _remote_fields(d, action, remote, remotes)
        return
    d.field(
        "remote", "Remote", remote, Input(remotes, optional=action == "fetch")
    )
    _destination(d, action, lists, remote)
    if action == "fetch":
        d.field("prune", "Remove obsolete remote-tracking branches", False)
    elif action == "pull":
        d.field("branch", "Remote branch", options=Input(optional=True))
        d.field("rebase", "Rebase local commits instead of merging", False)
    else:
        d.field(
            "branch",
            "Local branch",
            status.get("branch", ""),
            Input(context.local),
        )
        d.field("set_upstream", "Set upstream", not bool(status["upstream"]))
        d.field("tags", "Push all tags instead of the branch", False)
        d.fields["tags"].toggled.connect(d.fields["branch"].setDisabled)
        d.fields["tags"].toggled.connect(d.fields["set_upstream"].setDisabled)
        d.fields["tags"].toggled.connect(d._validate)


def _destination(d, action, lists, remote):
    address = Elided()
    d.form.addRow(label("Destination", dim=True), address)

    def show_destination(name):
        key = "push_url" if action == "push" else "url"
        urls = [r[key] for r in lists["remotes"] if r["name"] == name]
        address.setText(
            clean(
                ", ".join(urls) or ("Check remote" if name else "All remotes")
            )
        )

    d.fields["remote"].currentTextChanged.connect(show_destination)
    show_destination(remote)


def prompt(parent, action, context: DialogContext, submit):
    """Show a Git operation with selections offered as editable defaults."""
    d = _dialog(parent, action, context.status)
    if action == "init":
        d.field("branch", "Initial branch", "main")
    elif action == "clone":
        d.field("url", "Repository URL or path")
    elif action == "stash_save":
        d.field("message", "Description", options=Input(optional=True))
        d.field("include_untracked", "Include untracked files", False)
    elif action.startswith("stash_"):
        stashes = [i["name"] for i in context.lists["stashes"]]
        kind, value = context.selected
        stash = value if kind == "stashes" else "stash@{0}"
        d.field("name", "Stash", stash, Input(stashes))
    elif action.startswith("remote_") or action in ("pull", "push", "fetch"):
        _network_fields(d, action, context)
    else:
        _revision_fields(d, action, context)
    d.submit(submit)


def show_output(parent, message: str):
    dialog = QDialog(parent)
    dialog.setWindowTitle("Git output")
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.resize(S["overlay-min"], S["side-panel"])
    output = QPlainTextEdit(readOnly=True)
    output.setFont(code_font())
    output.setAccessibleName("Git output")
    output.setPlainText(message)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(*[S["dialog-margin"]] * 4)
    layout.setSpacing(S["gap"])
    layout.addWidget(output)
    layout.addLayout(row(None, button("Close", dialog.accept)))
    dialog.open()
