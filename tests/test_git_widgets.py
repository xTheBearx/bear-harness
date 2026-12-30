"""Exercise Git row identity and dialog defaults without running Git."""

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QWidget

from bear_harness.git_actions import TITLES
from bear_harness.git_dialogs import GitDialog, prompt
from bear_harness.git_tree import GitTree
from bear_harness.theme import Elided

LISTS = {
    "branches": [
        {"name": "main", "remote": False},
        {"name": "fork/main", "remote": True},
    ],
    "tags": [{"name": "v1"}],
    "remotes": [
        {"name": "origin", "url": "source", "push_url": "publish"},
        {"name": "fork", "url": "mirror", "push_url": "backup"},
    ],
}
STATUS = {"branch": "main", "root": "folder", "upstream": "fork/main"}


@pytest.fixture
def parent():
    app = QApplication.instance() or QApplication([])
    widget = QWidget()
    try:
        yield widget
    finally:
        widget.close()
        widget.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()


def test_staged_and_unstaged_rows_keep_distinct_keys_after_filter(parent):
    tree = GitTree()
    tree.setParent(parent)
    edits = dict(
        path="new", index="R", worktree="M", conflict=False, original="old"
    )
    conflict = dict(edits, path="other", conflict=True, original="")
    data = {"status": {"entries": [edits, conflict]}}
    selected = ("worktree", "new")
    assert tree.set_rows("changes", data, "", selected) == selected
    assert [tree.key(item) for item in tree.items] == [
        ("conflict", "other"),
        ("staged", "new"),
        selected,
    ]
    assert tree.set_rows("changes", data, "OLD", selected) == selected
    assert tree.keys() == [selected]
    assert tree.set_rows("changes", data, "conflict", selected) == (
        "conflict",
        "other",
    )
    assert tree.set_rows("changes", data, "missing", selected) is None
    assert not tree.records and not tree.keys()


def form(parent, action, selected):
    prompt(
        parent,
        action,
        TITLES[action],
        STATUS,
        LISTS,
        selected,
        lambda values: pytest.fail("unexpected submission"),
    )
    return parent.findChild(GitDialog)


def test_push_uses_upstream_and_updates_destination_on_remote_change(parent):
    dialog = form(parent, "push", ("branches", "main"))
    assert dialog.values()["remote"] == "fork"
    address = dialog.findChild(Elided)
    assert address.text() == "backup"
    dialog.fields["remote"].setCurrentText("origin")
    assert address.text() == "publish"
    dialog.fields["branch"].setEditText("")
    assert not dialog.apply.isEnabled()
    dialog.fields["tags"].setChecked(True)
    assert dialog.apply.isEnabled()
    assert not dialog.fields["branch"].isEnabled()
    assert not dialog.fields["set_upstream"].isEnabled()
    dialog.fields["tags"].setChecked(False)
    assert not dialog.apply.isEnabled()


def test_fetch_selection_overrides_upstream_and_permits_all_remotes(parent):
    dialog = form(parent, "fetch", ("remotes", "origin"))
    address = dialog.findChild(Elided)
    assert address.text() == "source"
    dialog.fields["remote"].setEditText("")
    assert address.text() == "All remotes"
    assert dialog.apply.isEnabled()


@pytest.mark.parametrize(
    ("action", "expected"),
    [
        ("branch_switch", "fork/main"),
        ("branch_delete", ""),
        ("branch_rename", ""),
    ],
)
def test_remote_branches_cannot_prefill_local_edits(parent, action, expected):
    dialog = form(parent, action, ("branches", "fork/main"))
    assert dialog.values()["name"] == expected
    assert dialog.apply.isEnabled() == bool(expected)
