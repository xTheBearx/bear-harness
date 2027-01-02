"""Exercise the desktop Git client in isolated offline projects."""

import os
import shutil
import subprocess
import time

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox

from bear_harness import window as gui
from bear_harness.git_dialogs import GitDialog
from bear_harness.preferences import settings
from bear_harness.sites import Site
from bear_harness.theme import S, apply

pytestmark = pytest.mark.skipif(
    not shutil.which("git"), reason="Git is not installed"
)


def settle(pane):
    deadline = time.monotonic() + 20
    while pane.busy or pane._delay.isActive():
        assert time.monotonic() < deadline, (pane.busy, pane.note.text())
        QApplication.processEvents()
        time.sleep(0.01)
    QApplication.processEvents()


def click(pane, name, /, **values):
    assert pane.actions[name].isEnabled(), (name, pane.note.text())
    pane.actions[name].trigger()
    dialog = QApplication.activeModalWidget()
    if dialog:
        assert isinstance(dialog, GitDialog)
        for key, value in values.items():
            field = dialog.fields[key]
            if isinstance(field, QComboBox):
                field.setEditText(value)
            elif isinstance(value, bool):
                field.setChecked(value)
            else:
                field.setText(value)
        assert dialog.apply.isEnabled()
        QTest.mouseClick(dialog.apply, Qt.MouseButton.LeftButton)
    else:
        assert not values
    settle(pane)
    assert not pane._last_error, pane._message


def _git_environment(monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Bear Test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.org")


@pytest.fixture
def window(tmp_path, monkeypatch):
    _git_environment(monkeypatch)
    app = QApplication.instance() or QApplication([])
    apply(app, "dark")
    Site(name="manual", url="https://example.org", open_in="copy").save()
    settings().setValue("site", "manual")
    project = tmp_path / "new project"
    project.mkdir()
    w = gui.MainWindow(project)
    w.resize(S["page-fit"], 640)
    w.show()
    QTest.qWait(40)
    try:
        QTest.keyClick(w, Qt.Key.Key_5, Qt.KeyboardModifier.ControlModifier)
        settle(w.git)
        assert w.git.active and w.git.stack.currentWidget() is w.git.empty
        assert w.git.actions["init"].isEnabled()
        yield w
    finally:
        for dialog in w.findChildren(GitDialog):
            dialog.reject()
        w.git.message.clear()
        w.close()
        w.deleteLater()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        apply(app)
        app.processEvents()


def first_commit(window):
    pane = window.git
    (window.project / "main.vhd").write_bytes(
        b"entity counter is\nend entity;\n"
    )
    click(pane, "init")
    assert pane.status["branch"] == "main"
    assert "+entity counter is" in pane.preview.toPlainText()
    click(pane, "stage")
    assert pane._selected == ("staged", "main.vhd")
    click(pane, "unstage")
    assert pane._selected == ("untracked", "main.vhd")
    QTest.mouseClick(pane.row_buttons["stage_all"], Qt.MouseButton.LeftButton)
    settle(pane)
    pane.message.setPlainText("Create counter")
    window.activateWindow()
    QApplication.processEvents()
    pane.message.setFocus()
    assert pane.message.hasFocus()
    assert pane.commit_button.isEnabled()
    QTest.keyClick(
        pane.message, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier
    )
    settle(pane)
    assert pane.status["head"] and not pane.status["entries"], pane._message
    assert not pane.message.toPlainText()


def _check_history_filter(pane):
    click(pane, "history")
    preview = pane.preview.toPlainText()
    assert (
        "Create counter" in preview
        and "main.vhd" in preview
        and "+end entity;" in preview
    )
    pane.tree.setFocus()
    QTest.keyClick(pane.tree, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    assert pane.filter.hasFocus()
    QTest.keyClicks(pane.filter, "missing")
    assert not pane.items and "No matches" in pane.preview.toPlainText()
    QTest.keyClick(pane.filter, Qt.Key.Key_Escape)
    settle(pane)
    assert len(pane.items) == 1


def test_commit_history_and_shortcuts(window, monkeypatch):
    w, pane = window, window.git
    first_commit(w)
    assert w.width() == S["page-fit"]
    assert not w.commands.commands["close"].isEnabled()
    assert w.assistant.isHidden()
    _check_history_filter(pane)
    w.commands.commands["light"].trigger()
    monkeypatch.setattr("bear_harness.git_view.HISTORY_SIZE", 1)
    click(pane, "changes")
    (w.project / "other.vhd").write_bytes(b"second file\n")
    click(pane, "refresh")
    click(pane, "stage_all")
    pane.message.setPlainText("Second commit")
    click(pane, "commit")
    click(pane, "history")
    assert "Second commit" in pane.preview.toPlainText()
    click(pane, "more")
    assert "Create counter" in pane.preview.toPlainText()
    assert not pane.actions["more"].isEnabled()
    click(pane, "newer")
    assert "Second commit" in pane.preview.toPlainText()
    w.show_code()
    assert not w.assistant.isHidden() and not pane.active
    assert not pane.actions["stage_all"].isEnabled()
    w.show_git()
    settle(pane)
    assert pane.mode == "history" and pane.active


def test_branch_stash_tag_and_discard_confirmation(window):
    pane = window.git
    first_commit(window)
    click(pane, "branches")
    click(pane, "branch_create", name="topic")
    assert pane.status["branch"] == "topic"
    click(pane, "tags")
    click(pane, "tag_create", name="v1", message="Annotated tag")
    assert pane._selected == ("tags", "v1")
    assert "Create counter" in pane.preview.toPlainText()
    file = window.project / "main.vhd"
    file.write_bytes(b"new work\n")
    click(pane, "changes")
    click(pane, "refresh")
    pane.actions["discard"].trigger()
    dialog = QApplication.activeModalWidget()
    assert isinstance(dialog, GitDialog)
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    assert file.read_bytes() == b"new work\n"
    click(pane, "stashes")
    click(pane, "stash_save", message="unfinished")
    assert "+new work" in pane.preview.toPlainText()
    assert "entity counter" in file.read_text()
    click(pane, "stash_pop")
    assert not pane.data["stashes"]
    assert file.read_text() == "new work\n"


def test_local_remote_push_tags_and_clone(window, tmp_path):
    pane = window.git
    first_commit(window)
    remote = tmp_path / "local.git"
    subprocess.run(
        ["git", "init", "--bare", "-b", "main", str(remote)], check=True
    )
    click(pane, "remotes")
    click(pane, "remote_add", url=str(remote))
    assert "local.git" in pane.preview.toPlainText()
    click(pane, "push")
    assert pane.status["upstream"] == "origin/main"
    click(pane, "tag_create", name="v1")
    click(pane, "push", tags=True)
    clone = tmp_path / "copy"
    clone.mkdir()
    window.switch_project(clone)
    settle(pane)
    assert not pane.status["is_repo"]
    click(pane, "clone", url=str(remote))
    assert pane.status["branch"] == "main"
    assert (clone / "main.vhd").read_text().startswith("entity counter")
    assert [tag["name"] for tag in pane.data["tags"]] == ["v1"]
