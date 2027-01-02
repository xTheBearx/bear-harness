"""Agents whose AI no longer knows what was said before."""

import json

import pytest
from PySide6.QtGui import QColor

from bear_harness.agent_table import FORGOT
from bear_harness.message_card import Earlier
from bear_harness.sites import home
from bear_harness.team import AgentProfile, load_team
from bear_harness.theme import C

from .support import EDIT, log_text, until
from .test_agent_mail import quiet, start, tell
from .test_api_agents import add, ask
from .test_side_by_side import words

BEFORE = "You worked here before, in a conversation that is gone."


def stop(w):
    w.close()
    assert w.backend.wait_closed(20)


@pytest.fixture
def later(make, server, api, project):
    """The program was started again. builder works on a website under
    writer, which has a key. idler was never used."""
    (project / "a.vhd").write_text("begin\n  q <= d;\nend;\n")
    w = make()
    site = w._chat
    w.rename_agent("builder", "Writes the receiver")
    add(w, "idler")
    add(w, "writer")
    w.set_lead("builder", "writer")
    api.replies.append("I am writer.")
    ask(w, "Who are you?")
    w.use_page(site)
    server.replies.append("The code word is heron.")
    ask(w, "Remember heron")
    stop(w)
    server.received.clear()
    api.asked.clear()
    w = make()
    w.show_agents()
    return w


def one(w, name):
    w._show_agents_state()
    rows = {r.name: r for r in w.agents.rows}
    assert name in rows, list(rows)
    return rows[name]


def colour(w, name, title="Agent"):
    table = w.agents.table
    line = [r.name for r in table.rows].index(name)
    return table.cell(line, title).foreground().color()


def go_to(w, name):
    w.choose_agent(one(w, name).key)
    return w._chat


def test_grey_until_it_was_reminded(later, server):
    w = later
    assert one(w, "builder").forgot and one(w, "writer").forgot
    assert not one(w, "idler").forgot and not one(w, "fake-2").forgot
    assert colour(w, "builder") == QColor(C["muted"])
    assert colour(w, "idler") == QColor(C["text"])
    assert one(w, "builder").cells()[2] == f"○ {FORGOT}"
    page = go_to(w, "builder")
    assert one(w, "builder").forgot  # it is open, and still knows nothing
    assert "no longer knows" in page.conversation.cards["forgot"].text()
    until(lambda: page.conversation.findChild(Earlier))
    server.replies.append("Done.")
    ask(w, "Go on")
    told = server.received[-1]
    assert told.count(BEFORE) == 1 and "heron" not in told
    assert 'your name is "builder". Your task: Writes the receiver' in told
    assert "Your lead is writer." in told and "@@tool" in told
    assert "Go on" in told
    assert not one(w, "builder").forgot and "forgot" not in (
        page.conversation.cards
    )
    assert colour(w, "builder") == QColor(C["text"])
    assert "Reminded builder who it is" in log_text(w)
    server.replies.append("Done again.")
    ask(w, "And on")
    assert BEFORE not in server.received[-1]
    assert "your name is" not in server.received[-1]


def test_message_of_another_agent_reminds_it(later, server, api):
    """The lead is reminded by the user, and the agent by its lead."""
    w = later
    go_to(w, "builder")
    go_to(w, "writer")
    api.replies += [tell("builder", "Write the receiver"), "I wait.", "Good."]
    server.replies.append("It is written.")
    start(w, "Let builder write it")
    assert quiet(w, 2) == ["answered", "read"]
    assert BEFORE in api.asked[0]["messages"][0]["content"]
    told = server.received[-1]
    assert BEFORE in told and "a task from your lead writer" in told
    assert not one(w, "builder").forgot and not one(w, "writer").forgot


def test_reminded_with_the_next_one_if_it_did_not_arrive(later, api):
    w = later
    page = go_to(w, "writer")
    api.problems.append((401, "No", {}))
    ask(w, "Hello")
    assert one(w, "writer").forgot and "forgot" in page.conversation.cards
    api.asked.clear()
    api.replies.append("Hello.")
    ask(w, "Hello")
    assert BEFORE in api.asked[-1]["messages"][0]["content"]
    assert not one(w, "writer").forgot


def test_what_was_allowed_before_is_asked_again(later, server):
    w = later
    page = go_to(w, "builder")
    server.replies += [EDIT, "Done."]
    start(w, "Change it")
    until(lambda: page.conversation.approval or not w._busy)
    assert page.conversation.approval
    assert "allowed then is allowed now" in server.received[0]
    w.assistant.allow.emit(page.conversation.approval)
    until(lambda: not w._busy)


def test_chat_that_is_closed_is_gone_as_well(later, api):
    w = later
    go_to(w, "idler")
    api.replies.append("I am idler.")
    ask(w, "Who are you?")
    assert not one(w, "idler").forgot
    assert {a.name: a.used for a in load_team()[0]}["idler"]
    w.close_chat(w._chat)
    assert one(w, "idler").forgot
    page = go_to(w, "idler")
    api.replies.append("Yes.")
    ask(w, "Are you there?")
    told = api.asked[-1]["messages"][0]["content"]
    assert BEFORE in told and 'your name is "idler"' in told
    assert "Your task" not in told
    assert "Who are you?" not in told
    assert "worked here before" not in words(page)


def test_file_of_an_older_version(tmp_path):
    """It does not say who was used, so everybody is reminded."""
    path = home() / "agents.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    agents = [{"name": "old", "site": "duck", "task": ""}]
    path.write_text(json.dumps({"agents": agents}))
    (agent,), _problem = load_team()
    assert agent.used and not agent.reminder
    agent.begin_again()
    assert 'your name is "old"' in agent.reminder


def test_only_one_that_is_kept_is_reminded():
    agent = AgentProfile("duck", "duck", used=True)
    agent.begin_again()
    assert not agent.reminder
