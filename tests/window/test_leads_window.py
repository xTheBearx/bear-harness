"""Leads in the window: arranging them, their decisions and the way back."""

import json
import re

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel

from bear_harness.decision_card import DecisionCard
from bear_harness.hierarchy import Rights
from bear_harness.sites import home
from bear_harness.team import load_team

from .support import EDIT, log_text, spin, until
from .test_agent_mail import press, start, tell
from .test_api_agents import add

OLD, NEW = "  q <= d;", '  q <= "<b>" & d;'


def deciding(decision="allow", reason="It is its task"):
    """A lead that answers the request it was given."""

    def reply(text):
        found = re.search(r"the code ([0-9a-f]{8})", text)
        call = {"code": found[1], "decision": decision}
        return (
            f"~~~~\n@@tool decide_request\n{json.dumps(call)}\n"
            f"@@reason\n{reason}\n@@end\n~~~~"
        )

    return reply


def command(text):
    call = json.dumps({"command": text})
    return f"~~~~\n@@tool run_command\n{call}\n@@end\n~~~~"


def waits_for(w, chat, decider):
    """Until the request of an agent is shown as its lead's, or the user's."""

    def there():
        talk = chat.conversation
        if not decider:
            return talk.approval
        card = talk.cards.get("lead")
        return card and card.decider == decider

    until(there)


@pytest.fixture
def led(make, api, server, project):
    """A website agent named fake, with an API agent named chief above it."""
    (project / "a.vhd").write_text(f"begin\n{OLD}\nend;\n")
    w = make()
    site = w._chat
    chief = add(w, "chief")
    w.use_page(site)
    w.set_lead("fake", "chief")
    return w, site, chief


def arrange(w, name=""):
    w.arrange_agents(name)
    return w.arranging


def test_api_lead_allows_an_edit_of_a_website_agent(led, server, api, project):
    w, site, _chief = led
    server.replies += [EDIT, "Done."]
    api.replies += [deciding(), "I allowed it."]
    start(w, "Invert q")
    until(lambda: w.decisions and not w.agents_busy)
    assert NEW in (project / "a.vhd").read_text()
    (decision,) = w.decisions
    assert (decision.asker, decision.decider) == ("fake", "chief")
    card = until(lambda: site.conversation.findChild(DecisionCard))
    words = log_text(w)
    assert "chief allowed this: Change a.vhd\n" in words
    assert "It is its task" in [one.text() for one in card.findChildren(QLabel)]
    assert site.conversation.approval is None
    # The user can still undo it, and take the authority back.
    press(site.conversation, "Undo")
    assert OLD in (project / "a.vhd").read_text()
    press(card, "Take authority back")
    assert not w.agent_tree().places["chief"].may("edits")
    server.replies += [EDIT, "Fine."]
    start(w, "Again")
    waits_for(w, site.conversation and site, "")
    w.assistant.decline.emit(site.conversation.approval, "not now")
    until(lambda: not w.agents_busy)
    assert w.decisions[-1].decider == "" and not w.decisions[-1].allowed
    assert w.decisions[-1].reason == "not now"


def test_website_lead_decides_edits_but_no_commands(led, server, api, project):
    w, site, chief = led
    w.set_lead("fake", "")
    w.set_lead("chief", "fake")
    w.use_page(chief)
    api.replies += [EDIT, command("echo one"), "Both done."]
    server.replies += [deciding("decline", "Ask me first"), "I declined."]
    start(w, "Invert q and say one")
    waits_for(w, chief, "")
    assert OLD in (project / "a.vhd").read_text()
    asked = api.asked[1]["messages"][-1]["content"]
    assert "Your lead fake declined: Ask me first" in asked
    w.assistant.allow.emit(chief.conversation.approval)
    until(lambda: not w.agents_busy)
    assert [d.decider for d in w.decisions] == ["fake", ""]
    assert "one" in api.asked[2]["messages"][-1]["content"]


def test_lead_that_only_says_yes_decides_nothing(led, server, api, project):
    w, site, _chief = led
    server.replies += [EDIT, "Done."]
    api.replies.append("I approve this request. Allowed.")
    start(w, "Invert q")
    waits_for(w, site, "")
    assert "chief did not decide" in site.conversation.approval.note
    assert OLD in (project / "a.vhd").read_text()
    w.assistant.allow.emit(site.conversation.approval)
    until(lambda: not w.agents_busy)
    assert NEW in (project / "a.vhd").read_text()


def test_user_decides_while_the_lead_reads(led, server, api, project):
    w, site, chief = led
    server.replies += [EDIT, "Done."]
    api.replies.append(["wait"])
    start(w, "Invert q")
    waits_for(w, site, "chief")
    spin()
    press(site.conversation, "Decide it myself")
    waits_for(w, site, "")
    assert w.assistant.conversation is site.conversation
    w.assistant.allow.emit(site.conversation.approval)
    until(lambda: NEW in (project / "a.vhd").read_text())
    w.backend.stop(chief.driver)
    api.go_on.set()
    until(lambda: not w.agents_busy)


def test_unsaved_work_is_the_users(led, server, api, project):
    w, site, _chief = led
    server.replies += [EDIT, "Fine."]
    server.delay = 0.5
    start(w, "Invert q")
    w.editor.open(project / "a.vhd")
    editor = w.editor.editors()[0]
    editor.insertPlainText("-- mine\n")
    api.replies.append(["wait"])
    waits_for(w, site, "")
    assert "unsaved changes" in site.conversation.approval.note
    w.assistant.decline.emit(site.conversation.approval, "")
    api.go_on.set()
    until(lambda: not w.agents_busy)
    assert OLD in (project / "a.vhd").read_text() and editor.dirty
    editor.document().setModified(False)


def test_arranging(led):
    w, _site, _chief = led
    add(w, "helper")
    window = arrange(w, "chief")
    assert window.title.text() == "chief"
    assert window.checks["edits"].isChecked()
    assert not window.checks["start"].isChecked()
    assert [window.lead.itemText(n) for n in range(window.lead.count())] == [
        "You",
        "helper",
    ]  # not fake, which is under it
    window.checks["commands"].click()
    assert w.agent_tree().places["chief"].rights.commands is False
    window.standin.setCurrentIndex(window.standin.findData("helper"))
    window.standin.activated.emit(window.standin.currentIndex())
    assert w.agent_tree().places["chief"].standin == "helper"
    window.lead.activated.emit(1)
    assert w.agent_tree().above("fake") == ["chief", "helper"]
    saved = {a.name: a for a in load_team()[0]}
    assert saved["chief"].lead == "helper" and saved["fake"].lead == "chief"
    w.show_agents()
    names = [row.cells()[0].strip() for row in w.agents.table.rows]
    assert names == ["helper", "└ chief", "└ fake"]
    press(window, "Close")
    until(lambda: w.arranging is None)


def drop(window, name, target):
    """Drop an agent onto another, or beside them all."""
    tree = window.tree
    items = tree.findItems(
        "*", Qt.MatchFlag.MatchWildcard | Qt.MatchFlag.MatchRecursive
    )
    named = {tree.name(item): item for item in items}
    tree.setCurrentItem(named[name])
    place = QPointF(tree.viewport().width() - 5, tree.viewport().height() - 5)
    if target is not None:
        place = QPointF(tree.visualItemRect(named[target]).center())
    tree.dropEvent(
        QDropEvent(
            place,
            Qt.DropAction.MoveAction,
            tree.mimeData([named[name]]),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )


def test_dragging_an_agent(led):
    w, _site, _chief = led
    window = arrange(w)
    drop(window, "fake", None)
    assert w.agent_tree().above("fake") == []
    drop(window, "chief", "fake")
    assert w.agent_tree().above("chief") == ["fake"]
    drop(window, "fake", "chief")
    assert w.agent_tree().above("fake") == []
    assert "cannot lead" in window.problem.text()
    drop(window, "fake", "fake")
    assert w.agent_tree().above("fake") == []
    drop(window, "chief", "")
    assert w.agent_tree().above("chief") == []
    assert window.problem.text() == ""


def test_arranging_from_the_keyboard(led):
    w, _site, _chief = led
    window = arrange(w, "fake")
    window.tree.setFocus()
    QTest.keyClick(window.tree, Qt.Key.Key_Up)
    assert window.name == "chief"
    window.checks["start"].setFocus()
    QTest.keyClick(window.checks["start"], Qt.Key.Key_Space)
    assert w.agent_tree().places["chief"].may("start")
    window.lead.setFocus()
    QTest.keyClick(window.lead, Qt.Key.Key_Escape)
    until(lambda: w.arranging is None)


def test_lead_starts_an_agent_only_with_the_tick(led, server, api):
    w, _site, chief = led
    call = json.dumps({"name": "tester", "task": "Runs the tests"})
    wish = f"~~~~\n@@tool start_agent\n{call}\n@@end\n~~~~"
    w.use_page(chief)
    api.replies += [wish, "It may not."]
    start(w, "Get help")
    until(lambda: not w.agents_busy and len(api.asked) == 2)
    asked = api.asked[1]["messages"][-1]["content"]
    assert "may not start" in asked
    w.change_lead("chief", {"rights": Rights(start=True)})
    api.replies += [wish, "Good.", tell("tester", "Run them"), "I wait."]
    api.replies += ["All pass.", "Thanks."]
    start(w, "Now you may")
    until(lambda: w.mail and not w.agents_busy)
    until(lambda: not any(m.open for m in w.mail.values()))
    tester = next(a for a in w.team if a.name == "tester")
    assert tester.started and tester.lead == "chief" and tester.kept
    assert w._chat is chief  # it opened behind
    assert w.agent_tree().places["tester"].may("edits")  # over no one
    assert "Runs the tests" in str([m["messages"] for m in api.asked])


def test_at_most_four_started(led, api):
    w, _site, _chief = led
    w.change_lead("chief", {"rights": Rights(start=True)})
    for n in range(4):
        w._start_under("chief", f"help{n}", "Helps")
    with pytest.raises(ValueError, match="4 agents already"):
        w._start_under("chief", "help5", "Helps")
    with pytest.raises(ValueError, match="does not allow"):
        w._start_under("help1", "deeper", "Helps")
    until(lambda: not w.agents_busy)


def test_decisions_list(led, server, api, project):
    w, _site, _chief = led
    server.replies += [EDIT, "Done."]
    api.replies += [deciding(reason="Fits <b>"), "Yes."]
    start(w, "Invert q")
    until(lambda: w.decisions and not w.agents_busy)
    w.show_decisions()
    pane = w.agents.decisions
    assert pane.table.rowCount() == 1
    QTest.mouseClick(
        pane.table.viewport(),
        Qt.MouseButton.LeftButton,
        pos=pane.table.visualItemRect(pane.table.item(0, 2)).center()
        + QPoint(1, 1),
    )
    assert NEW.strip() in pane.text.toPlainText()
    assert "chief allowed this for fake" in pane.head.text()
    w.agents.filter.setText("nothing like it")
    assert not pane.table.rowCount() and pane.none.isVisible()
    w.agents.filter.setText("chief")
    assert pane.table.rowCount() == 1
    press(pane, "Take authority back")
    assert not w.agent_tree().places["chief"].may("edits")
    assert pane.back.isHidden()


def test_renamed_and_removed_leads(led):
    w, _site, chief = led
    w.use_page(chief)
    w.rename_agent("boss", "")
    assert w.agent_tree().above("fake") == ["boss"]
    w._forget_agent(chief.agent)
    until(lambda: "boss" not in w.agent_tree().places)
    assert w.agent_tree().places["fake"].lead == ""


def test_hierarchy_is_there_after_a_restart(led, make):
    w, _site, _chief = led
    w.change_lead("chief", {"rights": Rights(commands=False)})
    w.close()
    assert w.backend.wait_closed(20)
    again = make()
    tree = again.agent_tree()
    assert tree.above("fake") == ["chief"]
    assert not tree.places["chief"].may("commands")
    assert (home() / "agents.json").exists()
