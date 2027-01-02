"""Offscreen interaction tests for the assistant, settings and diagnostics."""

import threading
import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractSlider, QApplication

from bear_harness import debug, dialogs, theme
from bear_harness.assistant import (
    AskBox,
    AssistantPanel,
    Conversation,
    TextBlock,
)
from bear_harness.attach import Part
from bear_harness.backend import Approval
from bear_harness.hdl import HdlSettings
from bear_harness.preferences import theme_mode
from bear_harness.record import log
from bear_harness.sites import home, load_site


@pytest.fixture(scope="module", autouse=True)
def app():
    app = QApplication.instance() or QApplication([])
    theme.apply(app, "dark")
    yield app
    theme.apply(app, "system")


def wait_for(check):
    end = time.monotonic() + 4
    while not check():
        assert time.monotonic() < end, "Timed out waiting for widget update"
        QTest.qWait(10)
        time.sleep(0.001)  # let worker threads run


def test_settings_filters_and_only_applies_confirmed_changes():
    dialog = dialogs.Settings(None, load_site("duck"), load_async=True)
    dialog.show()
    wait_for(dialog.ok.isEnabled)
    _check_page_search(dialog)

    applied = []
    dialog.applied.connect(lambda: applied.append(dialog.site_changed))
    dialog.theme.setCurrentText("Light")
    dialog.fields["url"].setText("https://example.com/chat")
    dialog.other.click()
    wait_for(lambda: applied)
    assert applied == [True] and dialog.isVisible()
    assert (
        theme_mode() == "light"
        and load_site("duck").url == "https://example.com/chat"
    )
    dialog.theme.setCurrentText("Dark")
    dialog.reject()
    assert theme_mode() == "light"


def _check_page_search(dialog):
    assert dialog.search.width() == dialog.pages.width()
    dialog.search.setText("vhdl standard")
    assert dialog.standard.isVisible()
    dialog.hcomp.setFocus()
    QTest.keyClick(
        dialog.hcomp, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier
    )
    assert dialog.search.hasSelectedText()
    dialog.search.setText("nonexistent")
    assert dialog.empty.isVisible()
    QTest.keyClick(dialog.search, Qt.Key.Key_Escape)
    assert (
        dialog.isVisible()
        and not dialog.search.text()
        and dialog.theme.isVisible()
    )


def test_cancel_during_slow_hcomp_validation_does_not_save(monkeypatch):
    workers = []
    release, done = threading.Event(), threading.Event()

    def slow_check(path):
        workers.append(threading.get_ident())
        release.wait(4)
        done.set()

    monkeypatch.setattr(dialogs, "program_version", slow_check)
    dialog = dialogs.Settings(None, load_site("duck"))
    dialog.show()
    dialog.hcomp.setText("hcomp")
    dialog.ok.click()
    try:
        wait_for(lambda: workers)
        assert workers[0] != threading.get_ident() and not dialog.ok.isEnabled()
        dialog.reject()
        assert not dialog.isVisible()
    finally:
        release.set()
    wait_for(done.is_set)
    QTest.qWait(50)
    assert not HdlSettings.load().hcomp


def test_unreadable_mcp_file_does_not_block_other_settings():
    path = home() / "mcp.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\xff")
    dialog = dialogs.Settings(None, load_site("duck"))
    dialog.show()
    assert dialog.problem.isVisible() and "mcp.json" in dialog.problem.text()
    dialog.ok.click()
    wait_for(lambda: not dialog.isVisible())
    assert path.read_bytes() == b"\xff"


def test_file_suggestion_after_emoji_keeps_text_to_right_of_cursor():
    ask = AskBox()
    ask.setPlainText("First line\nTry 🐻 @📁abTAIL")
    cursor = ask.textCursor()
    cursor.movePosition(QTextCursor.MoveOperation.End)
    cursor.movePosition(
        QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.MoveAnchor, 4
    )
    ask.setTextCursor(cursor)
    assert ask._typed() == "📁ab"
    ask._insert("📁abc file.vhd")
    assert ask.toPlainText() == 'First line\nTry 🐻 @"📁abc file.vhd" TAIL'


def test_many_parts_scroll_without_hiding_send(tmp_path):
    panel = AssistantPanel()
    panel.open_conversation()
    panel.resize(theme.S["side-panel-media"], 480)
    panel.show()
    for i in range(9):
        panel.add_part(Part(tmp_path / f"{'long' * 20}{i}.vhd"))
    wait_for(lambda: panel.attachments.verticalScrollBar().maximum() > 0)
    assert panel.ask.tabChangesFocus()
    assert panel.height() <= 480 and panel.rect().contains(
        panel.send_button.geometry()
    )
    panel.set_problem("Select a project")
    assert panel.send_button.toolTip() == "Select a project"
    assert len(panel.take_parts()) == 9 and not panel.attachments.isVisible()
    panel.close()


def test_conversation_follows_new_messages_only_when_at_bottom():
    convo = Conversation()
    convo.resize(290, 160)
    convo.show()
    bar = convo.verticalScrollBar()
    for _ in range(15):
        convo.add(TextBlock("Message"))
    wait_for(lambda: bar.maximum() and bar.value() == bar.maximum())
    bar.triggerAction(QAbstractSlider.SliderAction.SliderToMinimum)
    before = bar.maximum()
    convo.add(TextBlock("Read this later"))
    wait_for(lambda: bar.maximum() > before)
    QTest.qWait(45)  # include the queued scroll after the text has wrapped
    assert bar.value() == 0
    bar.triggerAction(QAbstractSlider.SliderAction.SliderToMaximum)
    before = bar.maximum()
    convo.add(TextBlock("At the bottom again"))
    wait_for(lambda: bar.maximum() > before and bar.value() == bar.maximum())
    convo.close()


def test_debug_does_not_block_on_git_and_clear_works_with_selection(
    monkeypatch,
):
    workers = []

    def version():
        workers.append(threading.get_ident())
        return "test version"

    monkeypatch.setattr(debug, "version", version)
    pane = debug.DebugPane(lambda: [])
    log.note("test", "selected log entry", "private reply")
    pane.start()
    wait_for(lambda: "test version" in pane.view.toPlainText())
    assert workers[0] != threading.get_ident()
    assert "selected log entry" in pane.view.toPlainText()
    assert "private reply" not in pane.view.toPlainText()
    pane.view.selectAll()
    pane.clear.click()
    assert "selected log entry" not in pane.view.toPlainText()
    pane.stop()
    pane.close()


def test_debug_log_follows_without_looking_all_the_time(monkeypatch):
    monkeypatch.setattr(debug, "version", lambda: "test version")
    pane = debug.DebugPane(lambda: [])
    pane.start()
    wait_for(lambda: "test version" in pane.view.toPlainText())
    wait_for(lambda: not pane._timer.isActive())
    QTest.qWait(700)
    assert not pane._timer.isActive()  # nothing happens, so nothing runs
    threading.Thread(target=log.note, args=("test", "late one")).start()
    wait_for(lambda: "late one" in pane.view.toPlainText())
    pane.view.selectAll()
    log.note("test", "while selected")
    QTest.qWait(700)
    assert "while selected" not in pane.view.toPlainText()
    pane.view.moveCursor(pane.view.textCursor().MoveOperation.End)
    wait_for(lambda: "while selected" in pane.view.toPlainText())
    pane.stop()
    log.note("test", "after it was closed")
    QTest.qWait(700)
    assert "after it was closed" not in pane.view.toPlainText()
    pane.close()


def test_send_state_switches_from_waiting_to_approval_and_back():
    panel = AssistantPanel()
    panel.open_conversation()
    panel.set_busy(True)
    assert not panel.send_button.isEnabled()
    approval = Approval(1, "Edit a file?", "Not yet written", True, None)
    panel.show_approval(approval, "One file")
    assert panel.send_button.isEnabled()
    assert "instead" in panel.send_button.toolTip()
    assert panel.stop_button.isEnabled()
    panel.close_approval()
    assert not panel.send_button.isEnabled()
    panel.set_busy(False)
    assert panel.send_button.isEnabled() and not panel.stop_button.isEnabled()
    panel.close()
