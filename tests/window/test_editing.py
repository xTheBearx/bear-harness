"""Editor toolbar, shortcuts, file contents and unsaved work."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from bear_harness import window as window_module
from bear_harness.editor import EditorPane, FileEditor

from .support import EDIT, spin, teach, until


@pytest.mark.parametrize(
    "data", [b"a\r\nb\r\n", b"a\nb", b"caf\xe9\n", "é\u00a0x\t\n".encode(), b""]
)
def test_saving_keeps_bytes(app, tmp_path, data):
    path = tmp_path / "x.vhd"
    path.write_bytes(data)
    editor = FileEditor(path)
    editor.save()
    assert path.read_bytes() == data


def test_typing_indents_and_comments(app, tmp_path):
    path = tmp_path / "x.vhd"
    path.write_text("  a <= b;\nc;\n")
    editor = FileEditor(path)
    editor.moveCursor(editor.textCursor().MoveOperation.EndOfLine)
    QTest.keyClick(editor, Qt.Key.Key_Return)
    QTest.keyClicks(editor, "x")
    assert editor.toPlainText().split("\n")[1] == "  x"
    editor.selectAll()
    editor.toggle_comment()
    assert editor.toPlainText() == "  -- a <= b;\n  -- x\n-- c;\n"
    editor.selectAll()
    editor.toggle_comment()
    assert editor.toPlainText() == "  a <= b;\n  x\nc;\n"


def test_tabs_unsaved_marks_and_find(app, project):
    pane = EditorPane()
    pane.set_project(project)
    pane.open(project / "a.vhd")
    pane.open(project / "a.vhd")
    editor = pane.current()
    assert pane.tabs.count() == 1
    editor.insertPlainText("x")
    assert pane.tabs.tabText(0) == "a.vhd *"
    (project / "a.vhd").write_bytes(b"changed outside")
    pane.reload_unchanged()
    assert editor.toPlainText().startswith("xbegin")  # unsaved work is kept
    editor.document().setModified(False)
    pane.reload_unchanged()
    assert editor.toPlainText() == "changed outside"
    pane.find_box.setText("OUT")
    pane.find()
    assert editor.textCursor().selectedText() == "out"


def test_editor_toolbar_reuses_the_menu_actions(app):
    pane = EditorPane()
    bar = pane.bar
    menus = [action.menu() for action in bar.menus.actions()]
    assert [menu.title() for menu in menus] == [
        "&File",
        "&Edit",
        "&Search",
        "&Lines",
    ]
    actions = [
        item
        for menu in menus
        for item in menu.actions()
        if not item.isSeparator()
    ]
    assert len(actions) == len(set(actions)) == len(bar.actions_)
    assert set(actions) == set(bar.actions_.values())
    tools = [a for a in bar.buttons.actions() if not a.isSeparator()]
    assert all(tool in actions for tool in tools)
    assert bar.actions_["save"] in tools
    assert bar.actions_["wrap"].isCheckable()
    pane.close()


def test_menus_do_what_they_say(app, project, monkeypatch):
    pane = EditorPane()
    actions = pane.bar.actions_
    assert not actions["new"].isEnabled() and not actions["find"].isEnabled()
    pane.set_project(project)
    pane.open(project / "a.vhd")
    pane.show()
    editor = pane.current()

    def text():
        return editor.toPlainText()

    def enabled():
        return {n for n, a in actions.items() if a.isEnabled()}

    _check_edit_actions(editor, actions, text, enabled)
    _check_saved_document(project, actions, text, enabled)
    _check_view_commands(pane, project, monkeypatch, enabled)
    pane.close()


def _check_edit_actions(editor, actions, text, enabled):
    assert not enabled() & {"save", "save_all", "undo", "redo", "cut", "copy"}
    editor.go_to(2)
    actions["indent"].trigger()
    assert text() == "begin\n    q <= d;\nend;\n" and enabled() >= {
        "save",
        "save_all",
        "undo",
    }
    actions["unindent"].trigger()
    actions["comment"].trigger()
    assert text() == "begin\n  -- q <= d;\nend;\n"
    actions["undo"].trigger()
    assert text() == "begin\n  q <= d;\nend;\n" and "redo" in enabled()
    actions["redo"].trigger()
    actions["comment"].trigger()
    editor.selectAll()
    assert enabled() >= {"cut", "copy"}


def _check_saved_document(project, actions, text, enabled):
    actions["copy"].trigger()
    actions["cut"].trigger()
    assert text() == ""
    actions["paste"].trigger()
    assert text() == "begin\n  q <= d;\nend;\n"
    actions["save"].trigger()
    assert (project / "a.vhd").read_bytes() == b"begin\r\n  q <= d;\r\nend;\r\n"
    assert "save" not in enabled()


def _check_view_commands(pane, project, monkeypatch, enabled):
    editor, actions = pane.current(), pane.bar.actions_
    actions["wrap"].trigger()
    assert (
        editor.lineWrapMode() == editor.LineWrapMode.WidgetWidth
        and pane.bar.right_click_menu()
    )
    monkeypatch.setattr(
        "PySide6.QtWidgets.QInputDialog.getInt", lambda *a: (3, True)
    )
    actions["goto"].trigger()
    assert editor.textCursor().blockNumber() == 2
    pane.show_diff(project / "a.vhd", "a\n", "b\n")
    assert "find" in enabled() and not enabled() & {
        "undo",
        "paste",
        "indent",
        "replace",
        "close",
    }


def test_whole_lines_can_be_moved_copied_and_deleted(app, tmp_path):
    path = tmp_path / "x.vhd"
    path.write_text("a\nb\U0001f600\nc")
    editor = FileEditor(path)
    editor.go_to(2)
    editor.moveCursor(editor.textCursor().MoveOperation.EndOfLine)

    def spot():
        return (
            editor.textCursor().blockNumber(),
            editor.textCursor().atBlockEnd(),
        )

    steps = (
        (editor.move_lines_up, "b\U0001f600\na\nc", 0),
        (editor.move_lines_up, "b\U0001f600\na\nc", 0),
        (editor.duplicate_lines, "b\U0001f600\nb\U0001f600\na\nc", 1),
        (editor.move_lines_down, "b\U0001f600\na\nb\U0001f600\nc", 2),
        (editor.move_lines_down, "b\U0001f600\na\nc\nb\U0001f600", 3),
        (editor.move_lines_down, "b\U0001f600\na\nc\nb\U0001f600", 3),
    )
    for act, text, line in steps:
        act()
        assert editor.toPlainText() == text and spot() == (line, True)
    _check_line_deletion(editor)


def _check_line_deletion(editor):
    editor.delete_lines()
    assert editor.toPlainText() == "b\U0001f600\na\nc"
    editor.go_to(1)
    editor.delete_lines()
    assert editor.toPlainText() == "a\nc"
    editor.selectAll()
    editor.delete_lines()
    assert editor.toPlainText() == ""
    editor.undo()
    assert editor.toPlainText() == "a\nc"


def test_find_and_replace(app, project):
    pane = EditorPane()
    pane.set_project(project)
    (project / "b.vhd").write_text("clk_en <= clk and CLK;\n-- clk\n")
    pane.open(project / "b.vhd")
    editor = pane.current()
    pane.find_box.setText("clk")
    pane.find()
    assert pane.found.text() == "1 of 4"
    pane.whole_words.setChecked(True)
    pane.find()
    assert (
        pane.found.text() == "1 of 3"
        and editor.textCursor().selectionStart() == 10
    )
    pane.find_back()
    assert pane.found.text() == "3 of 3"
    pane.replace_box.setText(r"\1clock")
    pane.find()
    pane.replace()
    assert editor.toPlainText() == "clk_en <= \\1clock and CLK;\n-- clk\n"
    assert editor.textCursor().selectedText() == "CLK"
    pane.match_case.setChecked(True)
    pane.replace()  # what is selected is no match any more, so it stays
    assert (
        editor.toPlainText().endswith("CLK;\n-- clk\n")
        and pane.found.text() == "1 of 1"
    )
    _check_replace_all(pane, editor)


def _check_replace_all(pane, editor):
    pane.replace_box.setText("ck")
    pane.replace_all()
    assert editor.toPlainText() == "clk_en <= \\1clock and CLK;\n-- ck\n"
    editor.undo()
    pane.match_case.setChecked(False)
    pane.whole_words.setChecked(False)
    pane.replace_box.setText("clk2")
    pane.replace_all()
    assert editor.toPlainText() == "clk2_en <= \\1clock and clk2;\n-- clk2\n"
    assert pane.found.text() == "3 replaced"
    editor.undo()
    assert editor.toPlainText() == "clk_en <= \\1clock and CLK;\n-- clk\n"
    pane.find_box.setText("nothing")
    pane.replace_all()
    assert pane.found.text() == "Not found"


def test_editor_keys(make, project):
    w = make()
    pane = w.editor
    w.show_code()
    pane.open(project / "a.vhd")
    w.activateWindow()
    until(lambda: pane.current().hasFocus())
    editor, key, mod = pane.current(), Qt.Key, Qt.KeyboardModifier
    editor.go_to(2)
    QTest.keyClick(editor, key.Key_D, mod.ControlModifier)
    assert editor.toPlainText() == "begin\n  q <= d;\n  q <= d;\nend;\n"
    QTest.keyClick(editor, key.Key_K, mod.ControlModifier | mod.ShiftModifier)
    QTest.keyClick(editor, key.Key_Up, mod.AltModifier)
    assert editor.toPlainText() == "begin\nend;\n  q <= d;\n"
    QTest.keyClick(editor, key.Key_Z, mod.ControlModifier)
    assert editor.toPlainText() == "begin\n  q <= d;\nend;\n"
    _check_search_keys(w, pane, editor)


def _check_search_keys(w, pane, editor):
    key, mod = Qt.Key, Qt.KeyboardModifier
    QTest.keyClick(editor, key.Key_H, mod.ControlModifier)
    until(lambda: pane.find_box.hasFocus() and pane.replace_row.isVisible())
    QTest.keyClicks(pane.find_box, "x")
    QTest.keyClick(pane.find_box, key.Key_Z, mod.ControlModifier)
    assert (
        pane.find_box.text() == ""
        and editor.toPlainText() == "begin\n  q <= d;\nend;\n"
    )
    QTest.keyClick(pane.find_box, key.Key_Escape)
    until(lambda: not pane.find_bar.isVisible() and editor.hasFocus())
    w.assistant.ask.setFocus()
    QTest.keyClick(w.assistant.ask, key.Key_Escape)
    assert w.assistant.ask.hasFocus()
    w.show_chat()
    assert not pane.bar.menus.isEnabled()


def test_unsaved_file_blocks_allow_until_confirmed(
    make, server, project, monkeypatch
):
    w = make()
    teach(w, server)
    server.replies += [EDIT, "Done."]
    w.editor.open(project / "a.vhd")
    w.send("go")
    until(lambda: w.assistant.approval)
    w.editor.editors()[0].insertPlainText("mine ")

    class Cancelled(window_module.QMessageBox):
        def exec(self):
            return 0

    monkeypatch.setattr(window_module, "QMessageBox", Cancelled)
    w.assistant.allow_button.click()
    spin(0.5)
    assert (
        w.assistant.approval and b"<b>" not in (project / "a.vhd").read_bytes()
    )
