"""Exercise merge conflicts in the production window offline."""

import shutil
import time

import pytest
from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from bear_harness import window as gui
from bear_harness.git_api import Repository
from bear_harness.git_dialogs import GitDialog
from bear_harness.preferences import settings
from bear_harness.sites import Site
from bear_harness.theme import S, apply

pytestmark = pytest.mark.skipif(
    not shutil.which("git"), reason="Git is not installed"
)
FILE = "clock divider.vhd"
BASE = "period <= 100;\n"
CURRENT = "period <= 200;\n"
INCOMING = "period <= 300;\n"


def _wait(pane, condition=lambda: True):
    deadline = time.monotonic() + 30
    while pane.busy or pane._delay.isActive() or not condition():
        assert time.monotonic() < deadline, (
            pane.busy,
            pane.note.text(),
            pane.status,
        )
        QApplication.processEvents()
        time.sleep(0.005)  # Give the Git worker and its pipe readers a turn.


def _diverged_project(tmp_path, monkeypatch):
    # Isolate Git writes and configuration, including the merge identity.
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Bear Test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.org")
    project = tmp_path / "controller"
    project.mkdir()
    repo = Repository(project)
    repo.run("init")

    def commit(text, message):
        (project / FILE).write_bytes(text.encode())
        repo.run("stage", all=True)
        repo.run("commit", message=message)

    commit(BASE, "Set the original period")
    repo.run("branch_create", name="topic", switch=True)
    (project / "timing.txt").write_bytes(b"timing\n")
    commit(INCOMING, "Increase the period on topic")
    repo.run("branch_switch", name="main")
    commit(CURRENT, "Double the period on main")
    return project


@pytest.fixture
def window(tmp_path, monkeypatch):
    project = _diverged_project(tmp_path, monkeypatch)
    app = QApplication.instance() or QApplication([])
    apply(app, "light")
    Site(name="manual", url="https://example.org", open_in="copy").save()
    settings().setValue("site", "manual")
    w = gui.MainWindow(project)
    try:
        w.resize(S["page-fit"] + S["side-panel-media"] + S["splitter"], 720)
        w.show()
        w.show_git()
        _wait(w.git, lambda: w.git.status.get("is_repo"))
        yield w
    finally:
        for dialog in w.findChildren(GitDialog):
            dialog.reject()
        w.git.conflict.load({})
        w.git.message.clear()
        for editor in w.editor.editors():
            editor.document().setModified(False)
        w.close()
        w.deleteLater()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        apply(app)
        app.processEvents()


def _dialog(pane, command):
    assert pane.actions[command].isEnabled()
    pane.actions[command].trigger()
    dialog = QApplication.activeModalWidget()
    assert isinstance(dialog, GitDialog)
    return dialog


def _merge(pane):
    dialog = _dialog(pane, "merge")
    dialog.fields["ref"].setEditText("topic")
    QTest.mouseClick(dialog.apply, Qt.MouseButton.LeftButton)
    _wait(pane)


def _answer_box(box, discard):
    if discard:
        for button in box.buttons():
            if box.buttonRole(button) == QMessageBox.ButtonRole.DestructiveRole:
                button.click()
                return
    box.reject()


def _answer_discard(action, discard=False):
    """Answer the actual modal prompt in its nested event loop."""
    prompted = []

    def respond():
        box = QApplication.activeModalWidget()
        if isinstance(box, QMessageBox):
            prompted.append(box.text())
            _answer_box(box, discard)

    QTimer.singleShot(0, respond)
    action()
    QApplication.processEvents()
    assert prompted


def _switch_conflict_preview(pane):
    # A cleanly merged file and a conflict are both shown. Selecting one must
    # never apply the previous row's preview to the new selection.
    if pane.side.isHidden():
        pane.actions["sidebar"].trigger()
    timing = next(item for item in pane.items if "timing.txt" in item.text(0))
    conflict = next(item for item in pane.items if FILE in item.text(0))
    pane.tree.setCurrentItem(timing)
    _wait(pane)
    assert (
        pane.detail.currentWidget() is pane.preview
        and "+timing" in pane.preview.toPlainText()
    )
    pane.tree.setCurrentItem(conflict)
    _wait(pane)


def _merge_from_branch_list(pane):
    pane.actions["branches"].trigger()
    pane.filter.setText("topic")
    _wait(pane)
    assert pane.mode == "branches" and len(pane.items) == 1
    _merge(pane)
    assert pane.mode == "changes" and not pane.filter.text()
    assert pane.status["operation"] == "merge"
    assert (
        pane.operation_bar.isVisible()
        and not pane.actions["continue"].isEnabled()
    )
    assert not pane.actions["stage_all"].isEnabled()
    assert pane.detail.currentWidget() is pane.conflict
    _switch_conflict_preview(pane)


def _edit_result(pane):
    view = pane.conflict
    assert pane.resolve_menu.isEnabled() and view.isVisible()
    assert [area.toPlainText() for area in view.sources.values()] == [
        CURRENT,
        BASE,
        INCOMING,
    ]
    assert not view.commands["manual"].isEnabled()
    QTest.mouseClick(view.buttons["ours"], Qt.MouseButton.LeftButton)
    view.result.moveCursor(QTextCursor.MoveOperation.End)
    view.result.insertPlainText("-- reviewed\n")
    expected = CURRENT + "-- reviewed\n"
    assert view.dirty() and view.result.toPlainText() == expected
    assert not pane.actions["refresh"].isEnabled()
    return expected


def _keep_unstaged_edits(window, expected):
    pane = window.git
    view = pane.conflict
    _answer_discard(lambda: pane.sections.setCurrentText("History"))
    assert pane.mode == "changes" and pane.sections.currentText() == "Changes"
    other = window.project.parent / "other"
    other.mkdir()
    _answer_discard(lambda: window.switch_project(other))
    assert window.project != other
    _answer_discard(window.close)
    assert window.isVisible()
    window.show_code()
    window.show_git()
    assert view.dirty() and view.result.toPlainText() == expected
    assert "<<<<<<<" in (window.project / FILE).read_text()


def _stage_and_continue(window, expected):
    pane = window.git
    view = pane.conflict
    QTest.mouseClick(view.buttons["manual"], Qt.MouseButton.LeftButton)
    _wait(pane)
    assert not view.dirty() and not any(
        e["conflict"] for e in pane.status["entries"]
    )
    assert {e["path"]: e["index"] for e in pane.status["entries"]} == {
        FILE: "M",
        "timing.txt": "A",
    }
    assert (window.project / FILE).read_bytes() == expected.encode()
    assert pane.actions["continue"].isEnabled()
    pane.actions["continue"].trigger()
    _wait(pane)
    assert pane.status["operation"] == "" and not pane.operation_bar.isVisible()
    assert not pane.status["entries"]


def test_merge_edit_stage_continue_and_history(window):
    pane = window.git
    assert window.panes.currentWidget() is pane
    _merge_from_branch_list(pane)
    expected = _edit_result(pane)
    _keep_unstaged_edits(window, expected)
    _stage_and_continue(window, expected)
    pane.actions["history"].trigger()
    _wait(pane)
    assert pane.mode == "history"
    commits = pane.data["history"]
    index = next(
        i for i, c in enumerate(commits) if c["hash"] == pane.status["head"]
    )
    assert len(commits[index]["parents"]) == 2
    pane.tree.setCurrentItem(pane.items[index])
    _wait(pane)
    preview = pane.preview.toPlainText()
    assert (
        pane.status["head"] in preview
        and FILE in preview
        and "+-- reviewed" in preview
    )


def test_stale_resolution_keeps_edits_and_abort_restores_files(window):
    pane = window.git
    window.resize(S["page-fit"], 680)
    _merge(pane)
    view = pane.conflict
    assert view.isVisible() and view.width() >= 540
    view.commands["theirs"].trigger()
    path = window.project / FILE
    path.write_bytes(b"external edit\n")
    view.commands["manual"].trigger()
    _wait(pane)
    assert path.read_bytes() == b"external edit\n"
    assert view.dirty() and view.result.toPlainText() == INCOMING
    assert "changed" in pane.note.text().lower()
    _answer_discard(
        lambda: pane.sections.setCurrentText("Branches"), discard=True
    )
    _wait(pane)
    assert not view.dirty()
    dialog = _dialog(pane, "abort")
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    assert pane.status["operation"] == "merge"
    dialog = _dialog(pane, "abort")
    QTest.mouseClick(dialog.apply, Qt.MouseButton.LeftButton)
    _wait(pane)
    assert not pane.status["operation"] and not pane.status["entries"]
    assert (
        path.read_bytes() == CURRENT.encode()
        and not (window.project / "timing.txt").exists()
    )


def test_merge_respects_unsaved_code(window):
    path = window.project / FILE
    window.show_code()
    window.editor.open(path)
    source = window.editor.current()
    source.insertPlainText("-- unsaved\n")
    window.show_git()
    _wait(window.git)
    _merge(window.git)
    assert not window.git.status["operation"]
    assert "save" in window.git.note.text().lower()
    assert source.dirty and source.toPlainText().startswith("-- unsaved")
    assert path.read_bytes() == CURRENT.encode()
