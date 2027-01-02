"""A role and a lead for a new agent, and agents that are moved."""

import pytest
from PySide6.QtWidgets import QLabel, QMenu, QMessageBox, QPushButton

from bear_harness.agent_roles import OWN
from bear_harness.message_card import MessageCard
from bear_harness.team import load_team

from .support import EDIT, log_text, spin, until
from .test_agent_mail import mail, start
from .test_agent_settings import settings
from .test_api_agents import add, ask, check, open_form
from .test_leads_window import deciding, waits_for
from .test_reminded import one


@pytest.fixture
def w(make, api, server, project):
    """A website agent named builder, in front, and the API agents chief and
    second."""
    (project / "a.vhd").write_text("begin\n  q <= d;\nend;\n")
    w = make()
    site = w._chat
    w.rename_agent("builder", "Builds")
    add(w, "chief")
    add(w, "second")
    w.use_page(site)
    w.show_agents()
    return w


def saved(name):
    return {a.name: a for a in load_team()[0]}[name]


def notes(w, name):
    return [
        m.text
        for m in w.mail.values()
        if m.kind == "note" and m.receiver == name and m.state == "waits"
    ]


def boxes(w):
    return [b for b in w.findChildren(QMessageBox) if b.isVisible()]


def answer(w, text):
    (box,) = until(lambda: boxes(w))
    said = f"{box.text()} {box.informativeText()}"
    next(b for b in box.findChildren(QPushButton) if b.text() == text).click()
    until(lambda: not boxes(w))
    return said


def first_request(api):
    return api.asked[-1]["messages"][0]["content"]


def test_api_agent_starts_with_a_role_under_a_lead(w, api):
    form = open_form(w)
    form.name.setText("checker")
    form.duty.list.setCurrentText("Reviewer")
    assert "look for faults" in form.duty.note.text()
    form.lead.list.setCurrentText("chief")
    assert "chief may approve its edits" in form.lead.note.text()
    form.key.secret.setText("secret")
    check(form)
    form.add.click()
    until(lambda: w.api_setup is None)
    agent = saved("checker")
    assert (agent.duty, agent.lead) == ("Reviewer", "chief")
    assert one(w, "checker").task == "Reviewer"
    (note,) = until(lambda: notes(w, "chief"))
    assert "checker reports to you" in note and "reviewer" in note
    assert not notes(w, "checker") and not w.agents_busy
    api.replies.append("Ready.")
    ask(w, "Look at a.vhd")
    told = first_request(api)
    assert "Your role: reviewer. You read what others changed" in told
    assert "It allows nothing by itself" in told
    assert "Your lead is chief." in told


def test_website_agent_starts_with_a_role_of_its_own(w, server):
    w.agents.new.click()
    setup = w.setup
    setup.form.sites.setCurrentText("fake")
    setup.form.name.setText("logger")
    setup.form.duty.list.setCurrentText(OWN)
    setup.form.duty.own.setText("You keep the  change log.")
    setup.form.lead.list.setCurrentText("chief")
    setup.go.click()
    until(lambda: setup.ready)
    agent = saved("logger")
    assert (agent.duty, agent.lead) == ("You keep the change log.", "chief")
    assert until(lambda: notes(w, "chief"))
    setup.go.click()
    server.replies.append("Ready.")
    ask(w, "Begin")
    assert "Your role: You keep the change log." in server.received[-1]


def test_role_is_changed_in_the_settings(w, server):
    server.replies += ["Hello.", "Yes."]
    ask(w, "Hello")
    about = settings(w, "builder").about
    about.duty.list.setCurrentText("Tester")
    about.save.click()
    assert saved("builder").duty == "Tester" and not about.save.isEnabled()
    ask(w, "Are you a tester?")
    assert "Your role: tester." in server.received[-1]
    about.duty.list.setCurrentText(OWN)
    about.duty.own.setText("x" * 301)
    about.save.click()
    assert "at most 300" in about.problem.text()
    assert saved("builder").duty == "Tester"


def test_notes_come_along_and_start_nothing(w, server, api):
    w.put_under("builder", "chief")
    assert until(lambda: notes(w, "chief")) and notes(w, "builder")
    spin(1.5)
    assert not api.asked and not server.received and not w.agents_busy
    assert one(w, "chief").kind == "idle"  # it does not need the user
    chief = next(p for p in w.browser.pages() if p.agent.name == "chief")
    card = chief.conversation.findChild(MessageCard)
    assert "what chief gets next" in card.why.text()
    server.replies.append("I see.")
    ask(w, "Go on")
    assert "You report to chief from now on" in server.received[-1]
    until(lambda: not notes(w, "builder"))
    w.use_page(chief)
    api.replies.append("Noted.")
    ask(w, "Who works for you?")
    assert "builder reports to you from now on" in first_request(api)
    assert not notes(w, "chief") and not mail(w)


def test_moved_at_work_only_after_a_yes(w, server, api, project):
    """The request that waits for the old lead goes to the new one."""
    w.set_lead("builder", "chief")
    site = w._chat
    server.replies += [EDIT, "Done."]
    api.replies += [["wait"]]
    start(w, "Invert q")
    waits_for(w, site, "chief")
    w.put_under("builder", "second")
    said = answer(w, "Cancel")
    assert "builder is at work. Move it to second?" in said
    assert "waits for chief goes to second" in said
    assert w.agent_tree().above("builder") == ["chief"]
    w.put_under("builder", "second")
    answer(w, "Move it")
    assert w.agent_tree().above("builder") == ["second"]
    waits_for(w, site, "second")
    card = site.conversation.cards["lead"]
    words = [label.text() for label in card.findChildren(QLabel)]
    assert "chief does not lead builder any more" in " ".join(words)
    api.replies.clear()
    api.replies += [deciding(reason="It fits"), "I allowed it."]
    api.go_on.set()
    until(lambda: w.decisions and not w.agents_busy)
    assert w.decisions[-1].decider == "second"
    # It heard of it in the same turn, with the result of its edit.
    assert "You report to second from now on" in server.received[-1]
    assert "<b>" in (project / "a.vhd").read_text()


def use_menu(w):
    w._agent_menu(w._chat, w.mapToGlobal(w.rect().center()))
    (menu,) = [m for m in w.findChildren(QMenu) if m.isVisible()]
    leads = next(a.menu() for a in menu.actions() if a.text() == "Reports to")
    next(a for a in leads.actions() if a.text() == "chief").trigger()
    menu.close()


@pytest.mark.parametrize("way", ["drag", "arrange", "menu", "settings"])
def test_every_way_asks_first(w, server, way):
    server.delay = 4
    server.replies.append("Done.")
    start(w, "Do it")
    until(lambda: w.agents_busy)
    if way == "drag":
        w.agents.table.moved.emit("builder", "chief")
    elif way == "arrange":
        w.arrange_agents("builder")
        lead = w.arranging.lead
        lead.setCurrentIndex(lead.findData("chief"))
        lead.activated.emit(lead.currentIndex())
    elif way == "settings":
        lead = settings(w, "builder").about.stands.lead.list
        lead.setCurrentIndex(lead.findData("chief"))
        lead.activated.emit(lead.currentIndex())
    else:
        use_menu(w)
    answer(w, "Cancel")
    assert w.agent_tree().above("builder") == []
    if way == "arrange":
        assert w.arranging.lead.currentText() == "You"
    if way == "settings":
        assert lead.currentText() == "You"
    until(lambda: not w.agents_busy)
    assert "Done." in log_text(w)


def test_idle_agent_is_moved_without_a_question(w):
    assert w.put_under("builder", "chief") == ""
    assert w.agent_tree().above("builder") == ["chief"] and not boxes(w)
    assert "chief may approve" in w.status.text()
    assert "builder is under chief" in w.put_under("chief", "builder")
