"""Ctrl+K: finding a command of the menus by its name."""

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QColor, QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bear_harness.command_search import CommandSearch, commands_of
from bear_harness.theme import C

from .support import spin, until

CTRL = Qt.KeyboardModifier.ControlModifier


def press(part, key, held=Qt.KeyboardModifier.NoModifier):
    QTest.keyClick(part, key, held)
    spin()


def opened(w) -> CommandSearch:
    """Open it by its key, wherever the keyboard is."""
    w.activateWindow()
    spin()
    press(QApplication.focusWidget() or w, Qt.Key.Key_K, CTRL)
    until(lambda: w.findChildren(CommandSearch))
    window = w.findChildren(CommandSearch)[-1]
    window.activateWindow()
    spin()
    assert window.field.hasFocus()
    return window


def names(window) -> list[str]:
    return [row.name for row in window.table.rows]


def find(window, name):
    return next(one for one in window.commands if one.name == name)


def test_every_command_of_the_menus_is_there_once(make):
    w = make()
    window = opened(w)
    shown = names(window)
    for name in ("Open project…", "Show branches", "New API agent…", "Quit"):
        assert name in shown
    assert "Git" in shown and "Search commands…" not in shown
    assert len({row.key for row in window.table.rows}) == len(shown)
    assert "Debug log" in shown
    assert find(window, "Show branches").place == "Git › Branches"
    window.reject()


def test_every_grey_command_has_a_reason(make):
    w = make()
    window = opened(w)
    assert not [r.name for r in window.commands if r.reason() == r.name]
    grey = [r.name for r in window.commands if not r.usable()]
    assert grey and not [n for n in grey if not find(window, n).reason()]
    window.reject()


def test_every_word_counts_and_names_come_first(make):
    w = make()
    window = opened(w)
    QTest.keyClicks(window.field, "AGENT new")
    assert names(window)[:3] == [
        "New website agent…",
        "New API agent…",
        "New outside agent…",
    ]
    window.field.setText("settings")
    assert names(window)[0] == "Settings…"  # it starts with the word
    assert "Agent settings…" in names(window)
    window.field.setText("no such thing")
    assert names(window) == []
    assert window.note.text() == "No command has these words."
    press(window.field, Qt.Key.Key_Down)
    press(window.field, Qt.Key.Key_Return)
    assert window.isVisible()
    press(window.field, Qt.Key.Key_Escape)
    until(lambda: not w.findChildren(CommandSearch))


def test_enter_runs_it_with_the_keyboard_back_in_its_place(make, project):
    w = make()
    w.editor.open(project / "a.vhd")
    code = w.editor.current()
    code.setFocus()
    before = code.toPlainText()
    window = opened(w)
    QTest.keyClicks(window.field, "select all")
    press(window.field, Qt.Key.Key_Return)
    until(lambda: code.textCursor().hasSelection())
    until(lambda: not w.findChildren(CommandSearch))
    assert code.toPlainText() == before
    window = opened(w)
    QTest.keyClicks(window.field, "debug log")
    while window.table.rows[window.table.currentRow()].name != "Debug log":
        press(window.field, Qt.Key.Key_Down)
    press(window.field, Qt.Key.Key_Return)
    until(lambda: w.panes.currentWidget() is w.debug)


def test_a_click_runs_a_command(make):
    w = make()
    window = opened(w)
    window.field.setText("rooms and tasks")
    place = window.table.visualItemRect(window.table.item(0, 0)).center()
    QTest.mouseClick(
        window.table.viewport(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(place),
    )
    until(lambda: w.panes.currentWidget() is w.agents)
    until(lambda: not w.findChildren(CommandSearch))


def test_grey_commands_say_why_and_do_nothing(make):
    w = make()
    w.show_agents()
    window = opened(w)
    window.field.setText("undo")
    assert names(window) == ["Undo"]
    assert window.note.text() == "Open Code first."
    assert "Open Code first." in window.field.accessibleDescription()
    cell = window.table.item(0, 0)
    assert cell.toolTip() == "Open Code first."
    assert cell.foreground().color() == QColor(C["disabled"])
    press(window.field, Qt.Key.Key_Return)
    assert window.isVisible()
    window.reject()


def test_it_follows_what_can_be_used(make):
    w = make()
    window = opened(w)
    window.field.setText("open project")
    action = w.menuBar().commands["project"]
    assert window.note.text() == ""
    w.menuBar().can("project", False, "Wait a moment.")
    until(lambda: window.note.text() == "Wait a moment.")
    action.setEnabled(True)
    until(lambda: window.note.text() == "")
    window.reject()


def test_keys_move_and_typing_goes_to_the_field(make):
    w = make()
    window = opened(w)
    table, field = window.table, window.field
    press(field, Qt.Key.Key_Up)
    assert table.currentRow() == 0
    press(field, Qt.Key.Key_PageDown)
    assert table.currentRow() == 10
    press(field, Qt.Key.Key_Up)
    assert table.currentRow() == 9
    table.setFocus()
    press(table, Qt.Key.Key_Down)
    assert table.currentRow() == 10
    assert window.note.text() == window.table.rows[10].reason()
    press(table, Qt.Key.Key_Q)
    assert field.hasFocus() and field.text() == "q"
    window.reject()


def test_a_switch_shows_that_it_is_on(make):
    w = make()
    w.show_code()
    shown = {c.name: c.cells() for c in commands_of(w.menuBar())}
    assert shown["Code"] == ("✓ Code", "View", "Ctrl+2")
    assert shown["Browser"][0] == "Browser"


def test_a_text_box_of_a_page_leaves_the_key_alone(make):
    """On Linux, it would delete the rest of the line."""
    w = make()
    w.show_chat()
    until(lambda: w.browser.web.focusProxy())
    page = w.browser.web.focusProxy()
    for key, free in ((Qt.Key.Key_K, True), (Qt.Key.Key_J, False)):
        event = QKeyEvent(QEvent.Type.ShortcutOverride, key, CTRL)
        event.ignore()
        assert w.browser.web.eventFilter(page, event) is free
        assert not event.isAccepted()
    opened(w).reject()
