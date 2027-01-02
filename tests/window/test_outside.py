"""Outside agents in the window: set up, at work, stopped and started again."""

import os

import pytest

from bear_harness.spending import spending
from bear_harness.team import load_team
from bear_harness.window_memory import NOTE

from .outside import add, check, open_form
from .support import NEW, OLD, idle, until
from .test_agent_mail import press
from .test_agents import rows
from .test_side_by_side import words

BOTH = pytest.mark.parametrize("kind", ["claude", "codex"])
CHANGE = ["edit", "a.vhd", "q <= d;", "q <= not d;"]


def ask(w, text="Invert q"):
    until(lambda: w.assistant.send_button.isEnabled())
    w.send(text)


def alive(number):
    try:
        os.kill(number, 0)
    except OSError:
        return False  # no process has this number any more
    state = open(f"/proc/{number}/stat").read().rsplit(")")[1].split()[0]
    return state != "Z"


@BOTH
def test_it_edits_runs_and_answers(make, stage, project, kind):
    w = make()
    page = add(w, kind=kind)
    (project / "a.vhd").write_bytes(OLD)
    stage.plays([CHANGE, ["run", "echo made > made.txt"], ["say", "Done."]])
    ask(w)
    approval = until(lambda: page.conversation.approval)
    assert approval.title == "Change a.vhd?" and approval.kind == "edit"
    assert approval.change[1:] == (OLD.decode(), NEW.decode())
    w._allow(approval)
    approval = until(
        lambda: (
            page.conversation.approval is not approval
            and page.conversation.approval
        )
    )
    assert approval.detail == "echo made > made.txt"
    assert not (project / "made.txt").exists()
    w._allow(approval)
    idle(w)
    assert (project / "made.txt").exists()
    said = words(page)
    assert "Done." in said and "Change a.vhd" in said
    assert "without asking" not in said
    first = stage.heard[0]
    assert "Use your own tools" in first["text"]
    assert "You are builder" in first["text"]
    assert "Invert q" in first["text"] and "read_file" not in first["text"]
    assert os.path.samefile(first["folder"], project)


@BOTH
def test_what_is_declined_is_not_done(make, stage, project, kind):
    """It hears why, and can go on with the rest."""
    w = make()
    page = add(w, kind=kind)
    stage.plays([CHANGE, ["say", "I left it."]], [["say", "Without it."]])
    ask(w)
    approval = until(lambda: page.conversation.approval)
    w._decline(approval, "Not that one")
    idle(w)
    assert (project / "a.vhd").read_bytes() == OLD
    if kind == "claude":
        assert "I left it." in words(page) and len(stage.heard) == 1
    else:
        assert "Without it." in words(page)
        assert "Not that one" in stage.heard[1]["text"]


@BOTH
def test_what_it_does_without_asking_shows(make, stage, project, kind):
    w = make()
    page = add(w, kind=kind)
    stage.plays([[*CHANGE, "no"], ["run", "echo x", "no"], ["say", "Done."]])
    ask(w)
    idle(w)
    said = words(page)
    assert "Run echo x, without asking" in said
    assert "Change a.vhd, without asking" in said
    assert (project / "a.vhd").read_bytes() == NEW
    if kind != "claude":  # which always asks, so this is not seen in time
        press(page.conversation, "Undo")
        assert (project / "a.vhd").read_bytes() == OLD


@BOTH
def test_reading(make, stage, project, kind):
    """What is in the project is open to it, apart from secrets."""
    (project / ".env").write_text("KEY=1\n")
    w = make()
    page = add(w, kind=kind)
    stage.plays([["read", "a.vhd"], ["read", ".env"], ["say", "Read."]])
    ask(w)
    if kind == "claude":
        approval = until(lambda: page.conversation.approval)
        assert approval.title == "Read .env? It may hold secrets."
        w._allow(approval)
    idle(w)
    said = words(page).splitlines()
    assert "Read a.vhd" in said
    mark = "" if kind == "claude" else ", without asking"
    assert f"Read .env{mark}" in said


@BOTH
def test_stop_leaves_nothing_running(make, stage, kind):
    w = make()
    page = add(w, kind=kind)
    stage.plays([["long", "child"], ["say", "Late."]], [["say", "Here."]])
    ask(w)
    child = stage.folder / "child"
    number = int(until(lambda: child.exists() and child.read_text()))
    assert alive(number)
    w.backend.stop(page.driver)
    idle(w)
    until(lambda: not alive(number))
    ask(w, "And now")
    idle(w)
    assert "Here." in words(page) and "Late." not in words(page)
    assert "You work with other agents" not in stage.heard[1]["text"]


@BOTH
def test_stop_while_it_waits_for_an_approval(make, stage, project, kind):
    w = make()
    page = add(w, kind=kind)
    stage.plays([CHANGE, ["say", "Done."]], [["say", "Here."]])
    ask(w)
    until(lambda: page.conversation.approval)
    w.backend.stop(page.driver)
    idle(w)
    assert not page.conversation.approval
    ask(w, "And now")
    idle(w)
    assert "Here." in words(page)
    assert (project / "a.vhd").read_bytes() == OLD


@BOTH
def test_a_crash_is_told_and_can_be_mended(make, stage, kind):
    w = make()
    page = add(w, kind=kind)
    stage.plays([["crash", "out of memory"]], [["say", "Here."]])
    ask(w)
    idle(w)
    said = words(page)
    assert "ended by itself, with exit code 3" in said
    assert "out of memory" in said
    ask(w, "Once more")
    idle(w)
    assert "Here." in words(page)


@BOTH
def test_it_goes_on_after_a_restart(make, stage, kind):
    w = make()
    page = add(w, kind=kind)
    stage.plays([["say", "First."]], [["say", "Second."]], [["say", "New."]])
    ask(w)
    idle(w)
    session = page.agent.outside.session
    assert session and load_team()[0][0].outside.session == session
    w.close()
    w = make()
    agent = w.team[0]
    assert not rows(w)["builder"].forgot
    w.choose_agent(agent)
    page = w._chat
    note = page.conversation.cards[NOTE]
    assert "can go on with its own conversation" in note.text()
    ask(w, "And then")
    idle(w)
    assert "Second." in words(page) and NOTE not in page.conversation.cards
    assert agent.outside.session == session
    assert "You work with other agents" not in stage.heard[1]["text"]
    w.new_chat()
    until(lambda: not w._busy and not agent.outside.session)
    ask(w, "Something else")
    idle(w)
    last = stage.heard[2]["text"]
    assert agent.outside.session not in ("", session)
    assert "You worked here before" in last and "Use your own tools" in last


@BOTH
def test_a_conversation_that_is_gone(make, stage, kind):
    """It is told again who it is, without the user having to send again."""
    w = make()
    add(w, kind=kind)
    stage.plays([["say", "First."]], [["say", "Second."]])
    ask(w)
    idle(w)
    w.close()
    for path in stage.folder.glob("session-*"):
        path.unlink()
    w = make()
    w.choose_agent(w.team[0])
    ask(w, "And then")
    idle(w)
    assert "Second." in words(w._chat)
    last = stage.heard[1]["text"]
    assert "You worked here before" in last and "And then" in last


def test_not_installed_and_not_signed_in(make, stage):
    w = make()
    form = open_form(w, "claude")
    assert not form.add.isEnabled() and form.copy.isChecked()
    form.command.setText("no-such-program-here")
    check(form, "bad")
    assert "was not found on this computer" in form.problem.text()
    assert form.fix.text.text().startswith("npm install -g @anthropic-ai/")
    assert form.fix.isVisible()
    form.reject()
    for kind in ("claude", "codex"):
        form = open_form(w, kind)
        stage.sign("signed-out")
        check(form, "bad")
        assert "not signed in" in form.problem.text()
        assert form.fix.text.text().endswith("login")
        stage.sign("signed-out", False)
        check(form)
        assert "Nothing was sent" in form.problem.text()
        assert form.fix.isHidden() and form.add.isEnabled()
        form.reject()
    assert not stage.heard


@BOTH
def test_signed_out_later(make, stage, kind):
    w = make()
    page = add(w, kind=kind)
    stage.sign("signed-out")
    ask(w, "Invert q")
    idle(w)
    assert "is not signed in. Run" in words(page)
    assert w.assistant.ask.toPlainText() == "Invert q"


def test_a_program_that_speaks_something_else(make, stage):
    w = make()
    form = open_form(w, "acp")
    stage.sign("other-version")
    check(form, "bad")
    assert "another version" in form.problem.text()
    form.command.setText("echo hello")
    check(form, "bad")
    assert "ended by itself" in form.problem.text()
    form.command.setText("")
    form.check.click()
    assert "Enter the command" in form.problem.text()


def test_a_program_with_fewer_abilities(make, stage, project):
    """One that allows only for good gets a no, and one that cannot go on
    with a conversation is told everything again."""
    w = make()
    for name in ("only-for-good", "forgetful"):
        stage.sign(name)
    page = add(w, kind="acp")
    stage.plays([CHANGE], [["say", "I left it."]], [["say", "Hello."]])
    ask(w)
    idle(w)
    assert (project / "a.vhd").read_bytes() == OLD
    assert not page.conversation.approval and "I left it." in words(page)
    assert "only be allowed for good" in stage.heard[1]["text"]
    w.close()
    w = make()
    w.choose_agent(w.team[0])
    ask(w, "And then")
    idle(w)
    assert "You worked here before" in stage.heard[2]["text"]


def test_cost_counts_only_where_it_is_a_bill(make, stage, monkeypatch):
    w = make()
    add(w, "key")
    stage.plays([["cost", 0.5]], [["cost", 0.75]])
    ask(w)
    idle(w)
    ask(w)
    idle(w)
    assert spending().agents["key"].dollars == 0.75  # it tells the whole
    assert rows(w)["key"].cost == "about $0.75"
    add(w, "silent", "codex")
    stage.plays([["say", "Hi."]])
    ask(w)
    idle(w)
    assert rows(w)["silent"].cost == "not measured"
    monkeypatch.setenv("FAKE_PAYS", "none")
    add(w, "plan")
    stage.plays([["cost", 9.0]])
    ask(w)
    idle(w)
    assert rows(w)["plan"].cost == "on its plan"
    assert "plan" not in spending().agents
