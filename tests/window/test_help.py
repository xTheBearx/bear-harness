"""The Help menu and its tab, the version, updates, and why things are grey."""

import re
import time
from importlib.metadata import version

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QAction, QKeySequence, QShortcut, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from bear_harness import window_help
from bear_harness.help_view import LARGEST, SMALLEST, topics
from bear_harness.update_window import UpdateWindow
from bear_harness.updates import Update

from .support import spin, until


def press(w, key, held=Qt.KeyboardModifier.NoModifier):
    w.activateWindow()
    spin()
    QTest.keyClick(QApplication.focusWidget() or w, key, held)
    spin()


def test_help_menu_and_version(make):
    w = make()
    menu = w.menuBar().actions()[-1]
    assert menu.text() == "&Help"
    assert [a.text() for a in menu.menu().actions()] == [
        "How to use Bear Harness",
        "Open diagnostics folder",
        "Check for updates…",
        "About Bear Harness",
    ]
    status = w.version.parentWidget()
    assert w.version.text() == f"v{version('bear-harness')}"
    assert w.version.isVisible() and w.version.property("dim")
    last = max(status.children(), key=lambda c: getattr(c, "x", int)())
    assert last is w.version


def test_help_is_a_tab_beside_the_files(make, project):
    w = make()
    w.editor.open(project / "a.vhd")
    w.activateWindow()
    w.editor.current().setFocus()
    spin()
    press(w, Qt.Key.Key_F1)
    help_ = w.help
    assert w.tabs.page() is help_ and w.tab_row.isVisible()
    shown = [
        w.tabs.tabText(i)
        for i in range(w.tabs.count())
        if w.tabs.isTabVisible(i)
    ]
    assert shown == ["a.vhd", "Help"]
    assert help_.list.currentItem().text() == "Start here"
    assert help_.list.hasFocus()
    w.show_code()
    w.show_help()
    press(w, Qt.Key.Key_W, Qt.KeyboardModifier.ControlModifier)
    assert help_ not in w.tabs.pages() and len(w.editor.editors()) == 1


def test_search_in_help_and_esc(make, project):
    w = make()
    w.editor.open(project / "a.vhd")
    w.show_help()
    help_ = w.help
    help_.search.setText("bring COPIES")
    left = [
        name for i, name in enumerate(topics()) if not help_.list.isRowHidden(i)
    ]
    assert left == ["Copies of the project"]
    assert "Bring in" in help_.text.toPlainText()
    help_.search.setText("zebra")
    assert help_.none.isVisible()
    help_.search.setFocus()
    press(w, Qt.Key.Key_Escape)
    assert not help_.search.text() and w.tabs.page() is help_
    press(w, Qt.Key.Key_Escape)
    assert w.tabs.page() is w.editor.current()


def _turn(text, up, held):
    middle = QPointF(20, 20)
    event = QWheelEvent(
        middle,
        text.mapToGlobal(middle),
        QPoint(),
        QPoint(0, 120 if up else -120),
        Qt.MouseButton.NoButton,
        held,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(text.viewport(), event)


def test_ctrl_and_the_wheel_size_the_help_text_only(make):
    w = make()
    w.show_help()
    text, control = w.help.text, Qt.KeyboardModifier.ControlModifier
    before = w.editor.zoom_percent, w.help.list.font().pixelSize()
    size = text.document().defaultFont().pixelSize()
    _turn(text, True, Qt.KeyboardModifier.NoModifier)
    assert text.percent == 100
    for _ in range(20):
        _turn(text, True, control)
    assert text.percent == LARGEST == 300
    assert text.document().defaultFont().pixelSize() == 3 * size
    for _ in range(20):
        _turn(text, False, control)
    assert text.percent == SMALLEST == 75
    assert (w.editor.zoom_percent, w.help.list.font().pixelSize()) == before


def _own_keys(w):
    """What the program itself listens to."""
    found = [k for a in w.findChildren(QAction) for k in a.shortcuts()]
    found += [s.key() for s in w.findChildren(QShortcut)]
    return {key.toString() for key in found if not key.isEmpty()}


def test_all_keys_are_those_of_the_program(make):
    w = make()
    assert (
        list(topics())[0] == "Start here" and list(topics())[-1] == "All keys"
    )
    rows = re.findall(r"^\| [^|]+ \| ([^|]+) \|$", topics()["All keys"], re.M)
    told = set()
    for row in rows:
        for keys in row.split(", "):
            told.add(QKeySequence(keys.replace("Enter", "Return")).toString())
    own = _own_keys(w)
    told -= {"", "Keys"}
    # A second key for the same, and keys that the request box reads itself.
    assert own - told == {"Ctrl+="}
    assert told - own == {"Return", "Shift+Return"}


def _silent(menu):
    """What is grey in this menu without a word about why."""
    for action in menu.actions():
        title = re.sub("&|…", "", action.text())
        if not action.isEnabled() and title:
            if action.toolTip().rstrip("…") == title:
                yield title
        elif inner := action.menu():
            yield from _silent(inner)


def test_what_is_grey_says_why(make):
    w = make()
    for show in (w.show_agents, w.show_code, w.show_chat, w.show_git):
        show()
        spin(0.2)
        for menu in w.menuBar().actions():
            menu.menu().aboutToShow.emit()
            assert list(_silent(menu.menu())) == []
        for button in w.findChildren(QPushButton):
            if button.isVisible() and not button.isEnabled():
                assert button.toolTip(), button.text()
    assert w.views.buttons["code"].toolTip() == "Code (Ctrl+2)"


def test_updates_are_looked_for_when_asked(make):
    w = make()
    asked = []

    def work():
        asked.append(1)
        time.sleep(0.3)
        return Update("v9.0.0 is there.", True, "git pull")

    window = UpdateWindow(w, work)
    window.show()
    assert (
        "Looking" in window.again.press.text() and not window.page.isVisible()
    )
    until(lambda: window.page.isVisible())
    assert window.words.text() == "v9.0.0 is there."
    assert window.command.text.text() == "git pull"
    window.look()
    QTest.keyClick(window, Qt.Key.Key_Escape)  # while it looks
    assert not window.isVisible()
    window.deleteLater()
    spin(0.5)
    assert len(asked) == 2


def test_diagnostics_folder_opens(make, monkeypatch):
    w, opened = make(), []
    monkeypatch.setattr(
        window_help.QDesktopServices,
        "openUrl",
        lambda url: opened.append(url.toLocalFile()) or True,
    )
    w.commands.commands["diagnostics"].trigger()
    assert opened == [str(window_help.folder())]
    assert window_help.folder().is_dir()
