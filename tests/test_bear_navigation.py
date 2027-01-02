"""Run the production desktop against a local, manual chat configuration."""

from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bear_harness import window as gui
from bear_harness.backend import Approval
from bear_harness.driver import find_browser
from bear_harness.frames import Notice
from bear_harness.preferences import settings, theme_mode
from bear_harness.sites import Site, home
from bear_harness.theme import S, app_icon, apply
from bear_harness.tools import Change


@pytest.fixture
def window(tmp_path):
    app = QApplication.instance() or QApplication([])
    apply(app, "light")
    Site(name="manual", url="https://example.org", open_in="copy").save()
    settings().setValue("site", "manual")
    project = tmp_path / "counter"
    project.mkdir()
    (project / "a.vhd").write_bytes(b"begin\n")
    (project / "b.vhd").write_bytes(b"end;\n")
    w = gui.MainWindow(project)
    w.resize(S["page-fit"], 640)
    w.show()
    QTest.qWait(40)
    yield w
    for editor in w.editor.editors():
        editor.document().setModified(False)
    w.close()
    w.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    apply(app)
    app.processEvents()


def test_home_and_settings_follow_override(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("BEAR_HARNESS_HOME", raising=False)
    default = tmp_path / ".bear-harness"
    assert home() == default
    default.mkdir()
    (default / "window.ini").write_text("[General]\nappearance=dark\n")
    assert theme_mode() == "dark"
    custom = tmp_path / "custom"
    monkeypatch.setenv("BEAR_HARNESS_HOME", str(custom))
    assert home() == custom and theme_mode() == "system"
    assert (
        Site(name="test", url="https://example.org").save()
        == custom / "sites" / "test.toml"
    )
    monkeypatch.setenv("BEAR_HARNESS_HOME", "")
    assert home() == default and theme_mode() == "dark"


def test_browser_override_takes_priority_over_site_choice(
    tmp_path, monkeypatch
):
    configured, override = tmp_path / "configured", tmp_path / "override"
    configured.touch()
    override.touch()
    monkeypatch.delenv("BEAR_HARNESS_BROWSER", raising=False)
    assert find_browser(str(configured)) == str(configured)
    monkeypatch.setenv("BEAR_HARNESS_BROWSER", str(override))
    assert find_browser(str(configured)) == str(override)
    monkeypatch.setenv("BEAR_HARNESS_BROWSER", "")
    assert find_browser(str(configured)) == str(configured)


def test_window_identity_theme_and_size(window):
    w = window
    assert w.windowTitle() == "Bear Harness"
    assert w.width() == S["page-fit"]
    assert (
        w.views.height() == S["views-bar"]
        and w.commands.height() == S["menu-bar"]
    )
    assert not w.tab_row.isVisible()
    assert all(tool.toolTip() for tool in w.views.buttons.values())
    icon = app_icon().pixmap(256, 256).toImage()
    assert icon.pixelColor(1, 1).alpha() == 0
    assert icon.pixelColor(128, 10).name() == "#61666b"
    original = w.palette().window().color()
    w.commands.commands["dark"].trigger()
    assert theme_mode() == "dark" and w.palette().window().color() != original
    w.commands.commands["light"].trigger()
    assert theme_mode() == "light" and w.palette().window().color() == original


def test_view_history_shortcuts_and_tab_positions(window):
    w = window
    w.editor.open(w.project / "a.vhd")
    w.editor.open(w.project / "b.vhd")
    w.editor.current().setFocus()
    QTest.qWait(30)
    ctrl = Qt.KeyboardModifier.ControlModifier
    alt = Qt.KeyboardModifier.AltModifier

    def press(key, modifier=ctrl):
        QTest.keyClick(QApplication.focusWidget() or w, key, modifier)
        QTest.qWait(20)

    assert w.tab_row.isVisible() and w.tab_row.height() == S["tab-row"]
    press(Qt.Key.Key_1)
    assert w.panes.currentWidget() is w.agents and not w.tab_row.isVisible()
    press(Qt.Key.Key_3)
    assert (
        w.panes.currentWidget() is w.browser
        and not w.editor.bar.menus.isEnabled()
    )
    assert w.tabs.tabRect(w.tabs.currentIndex()).x() == 0
    press(Qt.Key.Key_4)
    assert w.panes.currentWidget() is w.debug and not w.tab_row.isVisible()
    press(Qt.Key.Key_Left, alt)
    assert w.panes.currentWidget() is w.browser
    press(Qt.Key.Key_Right, alt)
    assert w.panes.currentWidget() is w.debug
    press(Qt.Key.Key_2)
    _check_editor_shortcuts(press, w)


def _check_editor_shortcuts(press, w):
    assert w.panes.currentWidget() is w.editor
    assert w.editor.current().path.name == "b.vhd"
    press(Qt.Key.Key_B)
    assert not w.editor.files_visible()
    press(Qt.Key.Key_B)
    assert w.editor.files_visible()
    press(Qt.Key.Key_Equal)
    assert w.editor.zoom_percent > 100
    press(Qt.Key.Key_0)
    assert w.editor.zoom_percent == 100


def test_close_reopen_and_middle_click(window):
    w = window
    file = w.project / "a.vhd"
    w.editor.open(file)
    w.editor.current().setFocus()
    QTest.qWait(20)
    ctrl = Qt.KeyboardModifier.ControlModifier
    QTest.keyClick(w.editor.current(), Qt.Key.Key_W, ctrl)
    assert w.editor.editor_for(file) is None
    assert w.commands.commands["reopen"].isEnabled()
    QTest.keyClick(w, Qt.Key.Key_T, ctrl | Qt.KeyboardModifier.ShiftModifier)
    for _ in range(100):
        if w.editor.editor_for(file):
            break
        QTest.qWait(10)
    assert w.editor.editor_for(file)
    w.editor.open(w.project / "b.vhd")
    QTest.qWait(30)
    index = w.tabs.pages().index(w.editor.editor_for(file))
    middle = Qt.MouseButton.MiddleButton
    target = w.tabs.tabRect(index).center()
    QTest.mousePress(w.tabs, middle, pos=target)
    QApplication.sendEvent(w.tabs, QEvent(QEvent.Type.WindowDeactivate))
    QTest.mouseRelease(w.tabs, middle, pos=target)
    assert w.editor.editor_for(file) is not None
    QTest.mouseClick(w.tabs, middle, pos=target)
    assert w.editor.editor_for(file) is None
    assert w.editor.current().path.name == "b.vhd"


class Discard(Notice):
    def exec(self):
        self.button = next(
            b
            for b in self.buttons()
            if self.buttonRole(b) == self.ButtonRole.DestructiveRole
        )

    def clickedButton(self):
        return self.button


@pytest.mark.parametrize("outcome", ["failed", "saved", "typed"])
def test_approval_only_replaces_the_revision_actually_approved(
    window, monkeypatch, outcome
):

    monkeypatch.setattr(gui, "Notice", Discard)
    w = window
    file = w.project / "a.vhd"
    w.editor.open(file)
    editor = w.editor.current()
    editor.insertPlainText("mine ")
    proposal = Approval(
        1, "Change a.vhd?", "", False, (file, "begin\n", "after\n")
    )
    assert w._may_replace(proposal)
    assert editor.dirty
    if outcome == "typed":
        editor.insertPlainText("new ")
    if outcome != "failed":
        file.write_bytes(b"after\n")
        w._files_changed([Change(file, "a.vhd", b"begin\n", b"after\n", [])])
    w._working(False)
    QTest.qWait(30)
    if outcome == "saved":
        assert editor.toPlainText() == "after\n" and not editor.dirty
    else:
        assert editor.dirty and editor.toPlainText().startswith("mine ")
        assert ("new " in editor.toPlainText()) == (outcome == "typed")


@pytest.mark.parametrize("forward", [True, False])
def test_focus_skips_covered_views_while_browser_keeps_running(window, forward):
    w = window
    for switch in (w.show_code, w.show_chat, w.show_debug):
        switch()
        start = w.views.buttons["code"]
        start.setFocus()
        seen = set()
        while True:
            widget = QApplication.focusWidget()
            if widget is start and seen:
                break
            assert widget and widget not in seen
            seen.add(widget)
            hidden = (w.editor, w.browser, w.debug, w.git)
            assert all(
                not pane.isAncestorOf(widget)
                for pane in hidden
                if pane is not w.panes.currentWidget()
            )
            assert w.focusNextPrevChild(forward)
        assert w.assistant.ask in seen
        assert any(
            w.panes.currentWidget().isAncestorOf(widget) for widget in seen
        )


def test_shared_menu_actions_are_attached_once(window):
    actions = window.commands.commands
    editor = window.editor.bar.actions_
    menus = {
        item.text().replace("&", ""): item.menu()
        for item in window.commands.actions()
    }
    assert menus["File"].actions().count(editor["save"]) == 1
    assert editor["close"].shortcut().isEmpty()
    assert editor["close"] not in menus["File"].actions()
    assert actions["close"] in menus["File"].actions()
    assert actions["git"] in menus["Git"].actions()
    assert actions["git"] in menus["View"].actions()
    assert window.views.buttons["git"].defaultAction() is actions["git"]
    assert all(menu.toolTipsVisible() for menu in menus.values())


def test_search_menu_connects_to_the_active_editor(window):
    pane = window.editor
    pane.open(window.project / "a.vhd")
    actions = pane.bar.actions_
    actions["replace"].trigger()
    assert pane.find_bar.isVisible() and pane.replace_row.isVisible()
    pane.find_box.setText("begin")
    QTest.keyClick(pane.find_box, Qt.Key.Key_Return)
    assert pane.current().textCursor().selectedText() == "begin"
    pane.replace_box.setText("start")
    QTest.keyClick(pane.replace_box, Qt.Key.Key_Return)
    assert pane.current().toPlainText() == "start\n"
    actions["find"].trigger()
    assert pane.find_bar.isVisible() and pane.replace_row.isHidden()
