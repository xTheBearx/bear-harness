"""A recovery copy belongs to one project and only restores unsaved editor
text."""

import os
import time

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bear_harness.editor import EditorPane
from bear_harness.tabs import Tabs


def _track_prompts(pane, answer):
    pane.answers = []
    pane.notices = []
    pane.recovery_notice.connect(pane.notices.append)

    def choose(drafts):
        pane.answers.append(drafts)
        return answer

    pane._ask_recovery = choose


@pytest.fixture
def session(tmp_path):
    app = QApplication.instance() or QApplication([])
    panes = []

    def open_session(folder="project", answer="restore", before_prompt=None):
        root = tmp_path / folder
        root.mkdir(exist_ok=True)
        pane = EditorPane(Tabs())
        panes.append(pane)
        _track_prompts(pane, answer)
        pane.set_project(root)
        if pane.recovery:
            if before_prompt:
                before_prompt(pane)
            drain(pane)
        return pane

    yield open_session
    for pane in panes:
        if pane.recovery:
            clean_exit(pane)
        pane.deleteLater()
    app.processEvents()


def drain(pane):
    pane.recovery.pool.submit(lambda: None).result(timeout=3)
    QApplication.processEvents()


def clean_exit(pane):
    store = pane.recovery
    pane.finish_recovery()
    store.pool.shutdown(wait=True)


def simulate_crash(pane):
    """Keep the written draft as if the previous process went away."""
    store = pane.recovery
    store.flush()
    store.pool.shutdown(wait=True)
    store.lock.unlock()
    pane.recovery = None
    return store.folder


def changed(pane, name="top.vhd"):
    path = pane.root / name
    path.write_bytes(b"before\r\n")
    pane.open(path)
    pane.current().insertPlainText("mine ")
    return path


def _assert_private_folder(pane, folder):
    assert not folder.is_relative_to(pane.root)
    if os.name != "nt":
        assert not folder.stat().st_mode & 0o077
        assert not next(folder.glob("*.draft")).stat().st_mode & 0o077


def test_recovery_does_not_replace_disk_or_hide_external_changes(
    session, monkeypatch
):
    pane = session()
    path = changed(pane)
    folder = simulate_crash(pane)
    _assert_private_folder(pane, folder)
    path.write_bytes(b"newer")
    assert not session("another").answers
    pane = session()
    assert len(pane.answers) == 1
    editor = pane.current()
    assert (
        editor.path == path
        and editor.dirty
        and editor.encoded() == b"mine before\r\n"
    )
    assert editor.disk == b"before\r\n"
    assert path.read_bytes() == b"newer"
    monkeypatch.setattr(pane, "confirm", lambda *_: False)
    assert not pane.save()
    assert path.read_bytes() == b"newer" and editor.dirty
    monkeypatch.setattr(pane, "confirm", lambda *_: True)
    assert pane.save()
    drain(pane)
    assert path.read_bytes() == b"mine before\r\n" and not list(
        folder.glob("*.draft")
    )


def test_ignore_secrets_and_leave_live_sessions_alone(session):
    pane = session()
    changed(pane, ".env")
    changed(pane, "id_test")
    path = changed(pane)
    pane.recovery.flush()
    drain(pane)
    other = session()
    assert other.recovery is None and not other.answers and other.notices
    folder = simulate_crash(pane)
    assert len(list(folder.glob("*.draft"))) == 1
    restored = session()
    assert [e.path for e in restored.editors()] == [path]


def test_deferred_prompt_and_explicit_discard(session):
    pane = session()
    path = changed(pane)
    folder = simulate_crash(pane)
    later = session(answer="later")
    assert later.answers and not later.editors()
    clean_exit(later)
    discard = session(answer="discard")
    assert discard.answers and not discard.editors()
    drain(discard)
    assert not list(folder.glob("*.draft"))
    assert path.read_bytes() == b"before\r\n"


def test_debounced_refresh_and_clean_close(session, monkeypatch):
    pane = session()
    store = pane.recovery
    store.timer.setInterval(20)
    changed(pane)
    pane.current().insertPlainText("latest ")
    assert not list(store.folder.glob("*.draft"))
    deadline = time.monotonic() + 3
    while store.timer.isActive():
        assert time.monotonic() < deadline
        QTest.qWait(10)
    drain(pane)
    assert len(list(store.folder.glob("*.draft"))) == 1
    monkeypatch.setattr(pane, "confirm", lambda *_: True)
    pane.close_page()
    drain(pane)
    assert not list(store.folder.glob("*.draft"))
    changed(pane)
    store.flush()
    clean_exit(pane)
    assert not list(store.folder.glob("*.draft"))
    assert not session().answers


@pytest.mark.parametrize("edited_before_prompt", [True, False])
def test_earlier_draft_survives_typing_before_prompt_or_after_ask_later(
    session, edited_before_prompt
):
    first = session()
    path = changed(first)
    folder = simulate_crash(first)
    (file,) = folder.glob("*.draft")
    previous = file.read_bytes()

    def type_new_text(pane):
        pane.open(path)
        pane.current().insertPlainText("newer ")
        pane.recovery.flush()

    if edited_before_prompt:
        second = session(before_prompt=type_new_text)
    else:
        second = session(answer="later")
        type_new_text(second)
    drain(second)
    assert second.notices and not second.recovery.pending
    assert second.current().toPlainText().startswith("newer ")
    clean_exit(second)
    assert file.read_bytes() == previous
    assert session().current().toPlainText().startswith("mine ")


def _assert_clean(pane, editor, store):
    drain(pane)
    assert (
        not editor.dirty
        and not store.pending
        and not list(store.folder.glob("*.draft"))
    )


def test_undo_and_save_while_writing_drop_only_clean_drafts(session):
    pane = session()
    path = changed(pane)
    editor = pane.current()
    store = pane.recovery
    store.flush()
    editor.undo()
    _assert_clean(pane, editor, store)
    editor.redo()
    assert editor.dirty and path in store.pending
    store.flush()
    pane.save_async()
    editor.insertPlainText("even newer ")
    deadline = time.monotonic() + 3
    while pane.saving:
        assert time.monotonic() < deadline
        QTest.qWait(10)
    assert editor.dirty and path.read_bytes() == b"mine before\r\n"
    store.flush()
    drain(pane)
    assert list(store.folder.glob("*.draft"))
    editor.undo()
    _assert_clean(pane, editor, store)
