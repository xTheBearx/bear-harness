"""Desktop editor contracts shared by the two Bear themes."""

import time

import pytest
from PySide6 import __version_info__
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog

from bear_harness import editor_io, file_io, theme
from bear_harness.editor import Blank, EditorPane


def wait_for(check):
    end = time.monotonic() + 4
    while not check():
        assert time.monotonic() < end, "Timed out waiting for the editor"
        QTest.qWait(10)


@pytest.fixture
def pane(tmp_path):
    app = QApplication.instance() or QApplication([])
    theme.apply(app, "dark")
    root = tmp_path / "project"
    root.mkdir()
    (root / "top.vhd").write_bytes(b"entity top is\r\nend;\r\n")
    view = EditorPane()
    view.set_project(root)
    view.resize(theme.S["page-fit"], 500)
    view.show()
    app.processEvents()
    yield view
    view.close()
    view.deleteLater()
    app.processEvents()
    theme.apply(app)


def test_project_panel_and_recent_files(pane):
    assert pane.splitter.handleWidth() == theme.S["splitter"]
    assert pane.tree.indentation() == theme.S["tree-indent"]
    path = pane.root / "top.vhd"
    pane.open(path)
    pane.close_page()
    start = pane.views.currentWidget()
    assert isinstance(start, Blank) and start.recent.item(0).text() == path.name
    pane.reopen()
    wait_for(pane.current)
    assert pane.current().path == path
    _check_restored_panel(pane, path)


def _check_restored_panel(pane, path):
    pane.splitter.moveSplitter(219, 1)
    width = pane.splitter.sizes()[0]
    pane.toggle_files()
    pane.saved.sync()
    again = EditorPane()
    try:
        again.set_project(pane.root)
        again.resize(pane.size())
        again.show()
        assert not again.files_visible()
        again.toggle_files()
        QApplication.processEvents()
        assert again.splitter.sizes()[0] == width
        assert again.recent_files() == [path]
        other = pane.root.parent / "second"
        other.mkdir()
        again.set_project(other)
        assert not again.recent_files()
    finally:
        again.close()
        again.deleteLater()


def test_theme_change_recolors_open_source_and_diff_without_losing_edits(pane):
    path = pane.root / "top.vhd"
    pane.open(path)
    editor = pane.current()
    editor.insertPlainText("-- edited\n")
    diff = pane.show_diff(path, "a\n", "b\n")
    pane.zoom_by(3)
    assert editor.zoom_percent == pane.zoom_percent == diff.zoom_percent == 130
    assert editor.font().pixelSize() > theme.T["body"]
    for mode in ("light", "dark"):
        theme.apply(QApplication.instance(), mode)
        assert (
            editor.highlighter.formats["keyword"].foreground().color().name()
            == theme.C["keyword"]
        )
        assert editor.dirty and editor.toPlainText().startswith("-- edited")
        assert diff.line_name(0) == "-" and diff.line_name(1).startswith("+")
        colors = [
            s.format.background().color().name() for s in diff.extraSelections()
        ]
        assert colors == [theme.C["removed"], theme.C["added"]]
        assert editor.font().pixelSize() > theme.T["body"]
    pane.zoom_by(0)
    assert editor.font().pixelSize() == theme.T["body"]


def test_late_reads_do_not_overwrite_edits_or_reopen_a_closed_project(
    pane, monkeypatch
):
    path = pane.root / "top.vhd"
    pane.open(path)
    scheduled = []
    monkeypatch.setattr(
        pane.reader, "start", lambda *args: scheduled.append(args)
    )
    path.write_bytes(b"changed on disk")
    result = editor_io.Source.read(path)
    pane.refresh_files_async()
    ticket, *_ = scheduled.pop()
    pane.current().insertPlainText("mine ")
    pane._read_done(ticket, path, result)
    assert pane.current().toPlainText().startswith("mine ")
    pane.close_all()
    pane.open_async(path)
    ticket, *_ = scheduled.pop()
    pane.cancel_opens()
    pane._read_done(ticket, path, result)
    assert pane.current() is None
    pane.open_async(path)
    ticket, *_ = scheduled.pop()
    pane.set_project(path.parent.parent)
    pane._read_done(ticket, path, result)
    assert pane.current() is None


def test_open_dialog_and_drop_are_nonblocking(pane, monkeypatch):
    pane.open_file()
    dialog = pane.findChild(QFileDialog)
    assert dialog.isVisible()
    dialog.reject()
    data = QMimeData()
    path = pane.root / "top.vhd"
    data.setUrls([QUrl.fromLocalFile(str(path))])
    args = (
        Qt.DropAction.CopyAction,
        data,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    origin = QPointF() if __version_info__ >= (6, 12) else QPoint()
    enter = QDragEnterEvent(origin, *args)
    pane.dragEnterEvent(enter)
    assert enter.isAccepted()
    event = QDropEvent(QPoint(), *args)
    pane.dropEvent(event)
    assert event.isAccepted()
    wait_for(pane.current)
    assert pane.current().path == path
    outside = pane.root.parent / "other.vhd"
    outside.write_bytes(b"outside")
    messages = []
    monkeypatch.setattr(pane, "warn", messages.append)
    pane.open_async(outside)
    wait_for(lambda: messages)
    assert "current project" in messages[0] and pane.current().path == path


def test_show_disk_only_clears_dirty_after_a_successful_reload(pane):
    path = pane.root / "top.vhd"
    pane.open(path)
    editor = pane.current()
    editor.insertPlainText("mine ")
    path.write_bytes(b"\0")
    with pytest.raises(OSError):
        pane.show_disk(path)
    assert editor.dirty and editor.toPlainText().startswith("mine ")
    path.write_bytes(editor.disk)
    pane.show_disk(path)
    assert not editor.dirty and editor.encoded() == editor.disk
    path.unlink()
    pane.show_disk(path)
    assert pane.current() is None


def test_incomplete_save_keeps_original_and_dirty_flag(pane, monkeypatch):
    path = pane.root / "top.vhd"
    before = path.read_bytes()
    pane.open(path)
    pane.current().insertPlainText("mine ")
    messages = []
    monkeypatch.setattr(pane, "warn", messages.append)

    class ShortWrite(file_io.QSaveFile):
        def write(self, data):
            return super().write(data[:1])

    monkeypatch.setattr(file_io, "QSaveFile", ShortWrite)
    assert not pane.save()
    assert messages and pane.current().dirty
    assert path.read_bytes() == before


def test_limit_applies_before_loading_large_files(tmp_path, monkeypatch):
    path = tmp_path / "long"
    path.write_bytes(b"abcd")
    monkeypatch.setattr(editor_io, "MAX_SIZE", 3)
    with pytest.raises(OSError, match="too large"):
        editor_io.Source.read(path)


def test_background_save_preserves_later_edits_and_undo(pane, monkeypatch):
    path = pane.root / "top.vhd"
    pane.open(path)
    editor = pane.current()
    editor.insertPlainText("-- snapshot\n")
    previous = editor.encoded()
    pending = []
    start = pane.writer.start
    monkeypatch.setattr(
        pane.writer, "start", lambda *args: pending.append(args)
    )
    pane.save_async()
    assert pane.saving and editor.dirty
    editor.insertPlainText("-- later\n")
    start(*pending.pop())
    wait_for(lambda: not pane.saving)
    assert editor.dirty and editor.disk == path.read_bytes() == previous
    editor.undo()
    assert not editor.dirty and editor.encoded() == previous
    editor.undo()
    assert editor.dirty


def test_background_save_all_stops_at_external_edit(pane, monkeypatch):
    first, second = pane.root / "top.vhd", pane.root / "second.vhd"
    second.write_bytes(b"original")
    for path in [first, second]:
        pane.open(path)
        pane.current().insertPlainText("mine ")
    first.write_bytes(b"changed on disk")
    prompted = []
    monkeypatch.setattr(pane, "confirm", lambda *args: prompted.append(args))
    pane.save_all_async()
    wait_for(lambda: not pane.saving)
    assert len(prompted) == 1 and all(e.dirty for e in pane.editors())
    assert (
        first.read_bytes() == b"changed on disk"
        and second.read_bytes() == b"original"
    )
    monkeypatch.setattr(pane, "confirm", lambda *_: True)
    pane.save_all_async()
    wait_for(lambda: not pane.saving)
    assert not any(e.dirty for e in pane.editors())
    assert (
        first.read_bytes().startswith(b"mine entity")
        and second.read_bytes() == b"mine original"
    )


def test_late_refresh_keeps_the_newer_snapshot_even_after_undo(pane):
    path = pane.root / "top.vhd"
    pane.open(path)
    editor = pane.current()
    pane._pending[101] = (path, editor.disk)
    pane._pending[102] = (path, editor.disk)
    newest = editor_io.Source.from_bytes(b"newest\n")
    stale = editor_io.Source.from_bytes(b"stale\n")
    pane._read_done(102, path, newest)
    editor.insertPlainText("local")
    editor.undo()
    assert not editor.dirty and editor.disk == newest.data
    pane._read_done(101, path, stale)
    assert editor.toPlainText() == "newest\n"
    assert editor.disk == newest.data


def test_cancelled_read_does_not_reopen_a_closed_page(pane):
    path = pane.root / "top.vhd"
    pane._pending[103] = (path, None)
    pane.cancel_opens()
    pane._read_done(103, path, editor_io.Source.read(path))
    assert pane.editor_for(path) is None
