"""Settings, compiler integration, undo and attachment workflows."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest

from bear_harness.assistant import ChangesCard
from bear_harness.chat import LABELS
from bear_harness.dialogs import AddSite, Settings
from bear_harness.editor import FileEditor
from bear_harness.hdl import HdlSettings
from bear_harness.protocol import ASKED, ATTACHED, KNOW_FIRST
from bear_harness.sites import load_site

from .support import EDIT, log_text, teach, until


def test_add_site_and_settings(app, harness_home):
    dialog = AddSite(None)
    dialog.name.setText("Work Portal")
    dialog.url.setText("http://ai.example")
    dialog._try()
    assert "https" in dialog.problem.text()
    dialog.url.setText("ai.example/chat")
    dialog._try()
    assert load_site("work-portal").url == "https://ai.example/chat"

    settings = Settings(None, load_site("work-portal"))
    settings.sending.setCurrentText("Bear Harness")
    settings.mcp.setPlainText("{bad")
    settings._try()
    assert "line 1" in settings.problem.text()
    settings.mcp.setPlainText('{"mcpServers": {}}')
    settings._try()
    assert (
        load_site("work-portal").submit == "auto" and settings.mcp_file.exists()
    )
    assert set(LABELS) <= set(settings.fields)


def test_linking_hcomp_and_checking_an_edit(make, server, project, hcomp):
    w = make()
    _link_compiler(w, project, hcomp)
    teach(w, server)
    server.replies += [
        EDIT.replace('q <= "<b>" & d;', "BAD <= d;"),
        "All done.",
    ]
    w.assistant.ask.setPlainText("Wrap q")
    w.assistant.send_button.click()
    until(lambda: w.assistant.approval)
    w.assistant.allow_button.click()
    until(lambda: "All done." in log_text(w))
    assert "- run_test: Simulate" in server.received[0]
    assert "a.vhd saved." in server.received[1]
    assert (
        "1 error in a.vhd.\na.vhd:2:3: BAD is not declared"
        in server.received[1]
    )
    assert "Check a.vhd: 1 error in a.vhd." in log_text(w)

    hcomp.unlink()
    w.backend.reload_servers()
    until(
        lambda: (
            "VHDL and Verilog are not checked: There is no program at"
            in log_text(w)
        )
    )


def _link_compiler(w, project, hcomp):
    until(lambda: "MCP: 0 servers" in w.assistant.servers.text())
    assert "hcomp" not in w.assistant.servers.text()
    settings = Settings(None, w.site)
    settings.hcomp.setText(str(project / "a.vhd"))
    settings._try()
    assert "a.vhd" in settings.problem.text() and not HdlSettings.load().hcomp
    settings.hcomp.setText(str(hcomp))
    settings.standard.setCurrentIndex(0)
    settings._try()
    assert settings.tools_changed and HdlSettings.load() == HdlSettings(
        str(hcomp), "93"
    )
    w.backend.reload_servers()
    until(lambda: "MCP: 0 servers, hcomp linked" in w.assistant.servers.text())


TWO_FILES = (
    EDIT
    + """~~~~
@@tool write_file
{"path": "tb/a_tb.vhd"}
@@content
entity a_tb is
end entity;
@@end
~~~~
"""
)


def test_undo_what_the_ai_changed(make, server, project, monkeypatch):
    w = make()
    teach(w, server)
    server.replies += [TWO_FILES, "All done.", "I see.", "Fine."]
    file, new = project / "a.vhd", project / "tb/a_tb.vhd"
    was = file.read_bytes()
    w.editor.open(file)
    editor = w.editor.current()
    card = _approve_both_changes(w)
    now = file.read_bytes()
    _check_editor_history(editor, was, now)
    _undo_all(card, editor, new, was)
    _report_undo(w, server)
    _check_newer_edits(w, card, (file, was, now), monkeypatch)
    # Put back and undone again since the last message, so there is nothing
    # new to say.
    server.received.clear()
    w.send("Go on")
    until(lambda: "Fine." in log_text(w) and not w._busy)
    assert server.received == ["Go on"]


def _check_editor_history(editor, was, now):
    # Ctrl+Z reaches back past the AI's change, and Ctrl+Y brings it back.
    editor.undo()
    assert editor.encoded() == was and editor.dirty
    editor.redo()
    assert editor.encoded() == now and not editor.dirty


def _undo_all(card, editor, new, was):
    file = editor.path
    card.every.click()
    assert file.read_bytes() == was and not new.parent.exists()
    assert (
        editor.toPlainText() == was.decode().replace("\r\n", "\n")
        and not editor.dirty
    )
    assert (
        card.every.text() == "Redo all"
        and "(undone)" in card.rows[0][0].toPlainText()
    )


def _report_undo(w, server):
    server.received.clear()
    w.send("Try again")
    until(lambda: "I see." in log_text(w) and not w._busy)
    note = (
        "Note: I undid your changes to a.vhd, tb/a_tb.vhd, so they are as "
        "they were before."
    )
    assert server.received == [f"{KNOW_FIRST}\n{note}\n\n{ASKED}\nTry again"]


def _check_newer_edits(w, card, snapshots, monkeypatch):
    file, was, now = snapshots
    # Work from after the change is never lost without a question.
    card.rows[0][1].click()
    assert file.read_bytes() == now
    file.write_text("mine")
    asked, answers = [], [False, True]
    monkeypatch.setattr(
        w.editor,
        "confirm",
        lambda text, yes: asked.append(text) or answers.pop(0),
    )
    card.rows[0][1].click()
    assert file.read_text() == "mine" and "a.vhd changed again" in asked[0]
    card.rows[0][1].click()
    assert file.read_bytes() == was


def test_send_lines_and_files_along(make, server, project):
    (project / "pins").mkdir()
    (project / "pins/top.xdc").write_text("# pins\n")
    (project / ".env").write_text("TOKEN=1\n")
    w = make()
    teach(w, server)
    server.replies += ["Got both.", "Got it."]
    w.editor.open(project / "a.vhd")
    _attach_selection(w)
    _complete_file_mention(w, server)
    _decline_sensitive_file(w, server, project)


def _attach_selection(w):
    editor = w.editor.current()
    cursor = editor.textCursor()
    cursor.setPosition(8)  # inside line 2
    cursor.movePosition(
        cursor.MoveOperation.NextCharacter, cursor.MoveMode.KeepAnchor, 3
    )
    editor.setTextCursor(cursor)
    w.editor.ask_about()
    assert [p.title for p in w.assistant.parts] == ["a.vhd, line 2"]
    w.editor.ask_about()  # the same lines are not added twice
    assert len(w.assistant.parts) == 1


def _complete_file_mention(w, server):
    ask = w.assistant.ask
    ask.insertPlainText("Explain with @to")
    popup = ask.completer.popup()
    until(popup.isVisible)
    QTest.keyClick(popup, Qt.Key.Key_Return)
    assert (
        ask.toPlainText() == "Explain with @pins/top.xdc "
        and not server.received
    )
    w.assistant.send_button.click()
    until(lambda: "Got both." in log_text(w) and not w._busy)
    assert server.received[0].endswith(
        f"Explain with @pins/top.xdc\n\n{ATTACHED}\n\na.vhd, lines 2-2 of "
        f"3:\n  q <= d;"
        "\n\npins/top.xdc, lines 1-1 of 1:\n# pins"
    )
    assert not w.assistant.parts and not ask.toPlainText()
    assert "Attached a.vhd, lines 2-2 of 3" in log_text(w)


def _decline_sensitive_file(w, server, project):
    ask = w.assistant.ask
    # A file that may hold secrets is asked about. Refusing gives the request
    # back.
    server.received.clear()
    w.editor.open(project / ".env")
    w.editor.ask_about()
    ask.setPlainText("Use this")
    w.assistant.send_button.click()
    until(lambda: w.assistant.approval)
    assert "secrets" in w.assistant.approval.title
    w.assistant.decline.emit(w.assistant.approval, "")
    until(lambda: not w._busy and ask.toPlainText() == "Use this")
    assert [p.path.name for p in w.assistant.parts] == [
        ".env"
    ] and not server.received


@pytest.mark.parametrize(
    "new", ["a\nX\nY\nc\nd\n", "a\nd\n", "", "a\nb\nc\nd\ne", "0\na\nb\nc\nd\n"]
)
def test_changes_from_disk_can_be_undone(app, tmp_path, new):
    path = tmp_path / "a.txt"
    path.write_text("a\nb\nc\nd\n")
    editor = FileEditor(path)
    assert not editor.document().isUndoAvailable()
    editor.moveCursor(QTextCursor.MoveOperation.End)
    editor.insertPlainText("mine\n")
    editor.save()
    path.write_text(new)
    editor.load()
    assert editor.toPlainText() == new and not editor.dirty
    editor.undo()
    assert editor.toPlainText() == "a\nb\nc\nd\nmine\n" and editor.dirty
    editor.undo()
    assert editor.toPlainText() == "a\nb\nc\nd\n"


def _approve_both_changes(w):
    w.send("Wrap q")
    for name in ("a.vhd", "a_tb.vhd"):
        until(
            lambda name=name: (
                w.assistant.approval and name in w.assistant.approval.title
            )
        )
        w.assistant.allow_button.click()
    until(lambda: "All done." in log_text(w) and not w._busy)
    (card,) = w.findChildren(ChangesCard)
    assert [n.toPlainText() for n, _ in card.rows] == [
        "a.vhd",
        "tb/a_tb.vhd (new)",
    ]
    return card
