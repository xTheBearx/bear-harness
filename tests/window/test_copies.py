"""Agents with a copy of the project of their own, in the window."""

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QMenu, QMessageBox, QPushButton

from bear_harness.agent_table import Row
from bear_harness.conversation import ChangesCard
from bear_harness.copy_ignored import IgnoredWindow
from bear_harness.copy_merge import CLASH
from bear_harness.team import load_team

from .support import NEW, OLD, allow, asked_of, call, edit, idle, until
from .test_api_agents import ask, open_form
from .test_side_by_side import words


def opened(w, agent=""):
    w.show_copies(agent)
    window = w.copy_window
    until(lambda: not window.busy)
    return window


def press_in_box(w, text):
    """Press a button of the question that is open."""

    def there():
        boxes = [b for b in w.findChildren(QMessageBox) if b.isVisible()]
        buttons = [b for box in boxes for b in box.findChildren(QPushButton)]
        return [b for b in buttons if b.text() == text]

    until(there, 3)[0].click()


def test_the_user_brings_it_in(changed, api, project):
    w, page = changed
    window = opened(w, page.agent)
    assert window.head.which.currentText() == "coder: 1 file"
    assert window.table.rows[0].cells() == (
        "a.vhd",
        "changed",
        "✓ Ready",
    )
    assert window.view.diff.added == window.view.diff.removed == 1
    assert window.bring.text() == "Bring in 1 file"
    window.bring.click()
    until(lambda: window.can_undo and not window.busy)
    assert (project / "a.vhd").read_bytes() == NEW
    assert window.state.text() == "✓ 1 file in the project changed"
    assert window.table.rows == [] and not window.bring.isEnabled()
    until(lambda: not w.copy_news(page.agent))
    assert "You brought 1 file into the project" in words(page)
    api.replies.append("Good.")
    ask(w, "Go on")
    assert "I brought your work on a.vhd into the project." in asked_of(api)


def test_undo_takes_it_out_again(changed, project):
    w, page = changed
    card = page.conversation.findChild(ChangesCard)
    assert card.title.text() == "Files changed in its copy"
    card.bring.click()
    window = w.copy_window
    until(lambda: not window.busy)
    assert window.undo.isHidden()
    window.bring.click()
    until(lambda: window.can_undo and not window.busy)
    window.undo.click()
    until(lambda: not (window.can_undo or window.busy))
    assert (project / "a.vhd").read_bytes() == OLD
    assert window.info.changed == ("a.vhd",)
    assert window.bring.text() == "Bring in 1 file"


def test_an_unticked_file_stays_out(changed, api, project):
    w, page = changed
    api.replies += [call("write_file", path="b.vhd", content="b"), "Done."]
    w.send("Add b.vhd")
    allow(w, page)
    idle(w)
    window = opened(w, page.agent)
    until(lambda: len(window.table.rows) == 2)
    window.table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
    assert window.bring.text() == "Bring in 1 file"
    window.bring.click()
    until(lambda: window.can_undo and not window.busy)
    assert (project / "b.vhd").exists()
    assert (project / "a.vhd").read_bytes() == OLD
    assert [r.key.name for r in window.table.rows] == ["a.vhd"]


def test_a_clash_is_settled_in_the_window(changed, project):
    w, page = changed
    (project / "a.vhd").write_bytes(OLD.replace(b"<= d", b"<= e"))
    window = opened(w, page.agent)
    row = window.table.rows[0]
    assert row.key.state == CLASH and not row.can_go
    assert row.cells()[2] == "⚠ Decide"
    assert not window.bring.isEnabled()
    settle = window.view.settle
    assert window.view.currentWidget() is settle
    assert settle.sources["ours"].toPlainText().count("q <= e;") == 1
    settle.commands["both"].trigger()
    settle.commands["manual"].trigger()
    assert window.table.rows[0].cells()[2] == "✓ Decided"
    window.bring.click()
    until(lambda: window.can_undo and not window.busy)
    both = b"begin\r\n  q <= e;\r\n  q <= not d;\r\nend;\r\n"
    assert (project / "a.vhd").read_bytes() == both


def test_one_of_two_files_is_taken_whole(changed, project):
    w, page = changed
    (project / "a.vhd").write_bytes(b"other\r\n")
    window = opened(w, page.agent)
    settle = window.view.settle
    assert not settle.commands["file_mark"].isVisible()
    assert not settle.commands["file_delete"].isVisible()
    settle.commands["file_theirs"].trigger()
    assert "copy's file" in window.table.rows[0].state()[1]
    window.bring.click()
    until(lambda: window.can_undo and not window.busy)
    assert (project / "a.vhd").read_bytes() == NEW


def test_unsaved_edits_come_first(changed, project, monkeypatch):
    w, page = changed
    w.editor.open(project / "a.vhd")
    editor = until(lambda: w.editor.editor_for(project / "a.vhd"))
    editor.insertPlainText("-- mine\n")
    window = opened(w, page.agent)
    monkeypatch.setattr(w.editor, "settle_unsaved", lambda why: False)
    window.bring.click()
    assert (project / "a.vhd").read_bytes() == OLD and editor.dirty
    monkeypatch.undo()


def test_a_copy_at_work_waits(changed, api):
    w, page = changed
    window = opened(w, page.agent)
    api.replies += [edit("end;", "end; -- x"), "Done."]
    w.send("Add a comment")
    approval = until(lambda: page.conversation.approval)
    assert "coder is at work in this copy" in window.state.text()
    assert not (window.bring.isEnabled() or window.away.isEnabled())
    desk = w.backend.copies
    desk.bring(window.id, window.items, {})  # all the same
    until(lambda: window.state.text().startswith("✕ coder is at work"))
    w._allow(approval)
    idle(w)
    until(lambda: window.bring.isEnabled())


def test_what_the_user_did_not_see_is_not_thrown_away(changed):
    w, page = changed
    number = page.agent.copy_id
    window = opened(w, page.agent)
    w.throw_copy_away(number, [])
    until(lambda: "More files were changed" in window.state.text())
    assert number in w.copies


def test_throwing_a_copy_away_asks_first(changed, api, project):
    w, page = changed
    folder = w.copies[page.agent.copy_id].folder
    window = opened(w, page.agent)
    window.away.click()
    box = until(lambda: window.findChild(QMessageBox))
    assert "1 file in it did not go into the project" in box.informativeText()
    assert "a.vhd" in box.informativeText()
    press_in_box(window, "Cancel")
    assert folder.exists()
    window.away.click()
    press_in_box(window, "Throw away 1 file")
    until(lambda: not w.copies)
    assert not folder.exists() and (project / "a.vhd").read_bytes() == OLD
    assert "No agent has a copy" in window.view.words.text()
    api.replies.append("Fine.")
    ask(w, "Start again")
    assert "I threw your earlier copy away" in asked_of(api)
    assert folder.exists()


def test_a_copy_without_its_agent_is_offered(changed, make, project):
    w, page = changed
    number = page.agent.copy_id
    w.remove_agent(page.agent)
    box = until(lambda: w.findChild(QMessageBox))
    assert "Its copy of the project stays too" in box.informativeText()
    press_in_box(w, "Remove")
    until(lambda: not w.owner_of(number))
    w.close()
    again = make()
    until(lambda: again.copies)
    talk = again._chat.conversation
    card = until(lambda: talk.cards.get("left copies"))
    card.findChild(QPushButton).click()
    window = again.copy_window
    assert window.head.which.currentText() == "coder (removed): 1 file"
    until(lambda: window.bring.isEnabled())
    window.bring.click()
    until(lambda: window.can_undo and not window.busy)
    assert (project / "a.vhd").read_bytes() == NEW


def test_the_copy_is_there_after_a_restart(changed, make, api, project):
    w, page = changed
    number = page.agent.copy_id
    w.close()
    again = make()
    until(lambda: again.copies)
    assert again.copies[number].changed == ("a.vhd",)
    agent = next(a for a in again.team if a.name == "coder")
    row = next(r for r in again._agent_rows() if r.name == "coder")
    assert row.news == "1 file to bring in"
    assert agent.own_copy and agent.copy_id == number
    again.choose_agent(agent)
    api.replies.append("I go on.")
    ask(again, "Go on")
    assert "You work in your own copy of this project." in asked_of(api)
    assert len(again.copies) == 1


def test_ignored_files_are_chosen(changed, project):
    w, page = changed
    (project / "venv").mkdir()
    (project / "venv" / "lib.py").write_text("x = 1\n")
    window = opened(w, page.agent)
    window.ignored.click()
    dialog = until(lambda: window.findChild(IgnoredWindow))
    check = dialog.checks["venv/"]
    assert check.text() == "venv/  (6 bytes)" and not check.isChecked()
    check.setChecked(True)
    dialog.use.click()
    root = w.copies[page.agent.copy_id].folder
    until(lambda: (root / "venv" / "lib.py").exists())


def test_new_agents_can_start_with_a_copy(make, api):
    w = make()
    form = open_form(w)
    form.name.setText("writer")
    form.key.secret.setText("secret")
    form.copy.setChecked(True)
    form.check.click()
    until(lambda: form.state == "ok")
    form.add.click()
    until(lambda: w.api_setup is None)
    agent = w._chat.agent
    assert agent.own_copy and agent.copy_id.startswith("writer-")
    assert load_team()[0][0].copy_id == agent.copy_id


def test_renaming_keeps_the_copy(changed, api):
    w, page = changed
    number = page.agent.copy_id
    w.rename_agent("builder", "")
    until(lambda: w.copies[number].agent == "builder")
    api.replies += [edit("end;", "end; -- x"), "Done."]
    w.send("Add a comment")
    approval = until(lambda: page.conversation.approval)
    assert approval.title == "Change a.vhd in the copy of builder?"
    w._decline(approval, "")
    idle(w)


def test_the_menus_lead_to_the_copies(changed):
    w, page = changed
    w._agent_menu(page, QPoint(0, 0))
    menus = w.findChildren(QMenu)
    texts = {a.text(): a for menu in menus for a in menu.actions()}
    texts["Changes in its copy…"].trigger()
    assert w.copy_window.id == page.agent.copy_id
    w.copy_window.reject()
    w.agents.copies.click()
    assert w.copy_window.isVisible()


def test_a_busy_agent_says_nothing_of_files_to_bring_in():
    row = Row(None, "busy", "a", "", "At work", "", "", "", news="1 file")
    assert row.cells()[2] == "◐ At work"
