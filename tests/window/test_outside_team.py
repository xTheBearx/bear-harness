"""Outside agents among the others: messages, leads, hand-overs and copies."""

from bear_harness.hierarchy import Rights
from bear_harness.mail_store import FROM_USER
from bear_harness.team import load_team

from .outside import add, check, command, open_form
from .support import NEW, OLD, asked_of, call, idle, until
from .test_agent_mail import mail, quiet, tell
from .test_agents import rows
from .test_api_agents import add as add_api
from .test_leads_window import deciding, waits_for
from .test_outside import BOTH, CHANGE, ask
from .test_side_by_side import words
from .test_team_work import settled


@BOTH
def test_it_talks_with_another_agent(make, stage, api, kind):
    w = make()
    add_api(w, "helper")
    page = add(w, kind=kind)
    api.replies.append("It is 8 bits wide.")
    stage.plays(
        [["say", "I ask."], ["say", tell("helper", "How wide is q?")]],
        [["say", "Then I wait."]],
        [["say", "So q is a byte."]],
    )
    ask(w, "How wide is q?")
    until(lambda: "So q is a byte." in words(page))
    assert quiet(w, 2) == ["answered", "read"]
    assert "How wide is q?" in asked_of(api)
    assert "It is 8 bits wide." in stage.heard[2]["text"]
    assert "I ask." in words(page) and "@@tool" not in words(page)


@BOTH
def test_its_lead_decides_an_edit(make, stage, api, kind):
    w = make()
    add_api(w, "chief")
    page = add(w, kind=kind)
    w.set_lead("builder", "chief")
    api.replies += [deciding(), "I allowed it."]
    stage.plays([CHANGE, ["run", "echo one"], ["say", "Done."]])
    ask(w)
    waits_for(w, page, "")  # commands are not for this lead
    assert (w.project / "a.vhd").read_bytes() == NEW
    (decision,) = w.decisions
    assert (decision.asker, decision.decider) == ("builder", "chief")
    assert page.conversation.approval.detail == "echo one"
    w._allow(page.conversation.approval)
    until(lambda: not w.agents_busy)
    assert "Done." in words(page)


@BOTH
def test_it_leads_and_decides(make, stage, api, kind):
    w = make()
    add(w, "chief", kind)
    page = add_api(w, "worker")
    w.set_lead("worker", "chief")
    w.use_page(page)
    edit = (
        '~~~~\n@@tool edit_file\n{"path": "a.vhd"}\n@@old\n  q <= d;\n'
        "@@new\n  q <= not d;\n@@end\n~~~~"
    )
    api.replies += [edit, "Done."]
    stage.plays([["decide", "allow"]], [["say", "I allowed it."]])
    ask(w)
    until(lambda: w.decisions and not w.agents_busy)
    assert w.decisions[0].decider == "chief" and w.decisions[0].allowed
    assert (w.project / "a.vhd").read_bytes() == NEW
    assert "You lead" in stage.heard[0]["text"]


@BOTH
def test_it_starts_a_helper_and_keeps_tasks(make, stage, kind):
    """The helper runs the same program, with a conversation of its own."""
    w = make()
    page = add(w, "chief", kind)
    w.change_lead("chief", {"rights": Rights(start=True)})
    head = '{"name": "tester", "task": "Runs them"}'
    start = f"~~~~\n@@tool start_agent\n{head}\n@@end\n~~~~"
    stage.plays(
        [["say", start]],
        [["say", "I wait."]],
        [["say", call("add_task", text="Run the tests")]],
        [["say", "All set."]],
    )
    ask(w, "Get help")
    until(lambda: any(a.name == "tester" for a in w.team))
    tester = w.team[-1]
    until(lambda: not w.agents_busy and "I wait." in words(page))
    ask(w, "Plan it")
    until(lambda: not w.agents_busy and "All set." in words(page))
    assert tester.lead == "chief" and tester.outside.kind == kind
    assert not tester.outside.session
    w.show_rooms()
    until(lambda: w.agents.rooms.list.table.rowCount() == 1)
    stage.plays([["say", "I am the tester."]])
    w.choose_agent(tester)
    ask(w, "Who are you?")
    idle(w)
    assert "I am the tester." in words(w._chat)
    assert tester.outside.session != page.agent.outside.session


@BOTH
def test_a_question_to_several_changes_nothing(make, stage, project, kind):
    w = make()
    add(w, kind=kind)
    stage.plays([CHANGE, ["say", "With a FIFO."]], [["say", "With a FIFO."]])
    w.ask_agents(["builder"], "How should we do it?")
    until(lambda: mail(w) and not w.agents_busy)
    until(lambda: any(m.text == "With a FIFO." for m in mail(w)))
    assert (project / "a.vhd").read_bytes() == OLD
    if kind != "claude":
        assert "Only answer the question" in stage.heard[1]["text"]


@BOTH
def test_work_is_handed_over_to_it_and_by_it(make, stage, api, kind):
    w = make()
    add_api(w, "next")
    page = add(w, kind=kind)
    stage.plays([CHANGE, ["say", "Half of it is done."]])
    ask(w)
    w._allow(until(lambda: page.conversation.approval))
    idle(w)
    w.hand_over("builder")
    window = w.handing
    until(lambda: window.ready and window.text.toPlainText())
    text = window.text.toPlainText()
    assert "> Files that builder changed: a.vhd" in text
    assert "> builder: Half of it is done." in text
    window.to.setCurrentText("next")
    api.replies.append("I go on.")
    window.hand.click()
    (message,) = settled(w, 1)
    assert message.kind == FROM_USER
    w.hand_over("next")
    window = w.handing
    until(lambda: window.ready and window.text.toPlainText())
    window.to.setCurrentText("builder")
    stage.plays([["say", "And I end it."]])
    window.hand.click()
    settled(w, 2)
    assert "Take over the work of the agent next" in stage.heard[-1]["text"]
    assert "And I end it." in words(page)


@BOTH
def test_it_works_in_a_copy(make, stage, project, kind):
    w = make()
    page = add(w, kind=kind, copy=True)
    assert load_team()[0][0].own_copy
    stage.plays([CHANGE, ["run", "pwd > where.txt"], ["say", "Done."]])
    ask(w)
    first = until(lambda: page.conversation.approval)
    assert first.title == "Change a.vhd in the copy of builder?"
    w._allow(first)
    second = until(
        lambda: (
            page.conversation.approval is not first
            and page.conversation.approval
        )
    )
    assert second.title == "Run this command in the copy of builder?"
    w._allow(second)
    idle(w)
    assert (project / "a.vhd").read_bytes() == OLD
    until(lambda: w.copies[page.agent.copy_id].changed)
    copy = w.copies[page.agent.copy_id]
    assert (copy.folder / "a.vhd").read_bytes() == NEW
    assert stage.heard[0]["folder"] == str(copy.folder)
    assert copy.changed == ("a.vhd", "where.txt")


def test_roles_leads_and_settings(make, stage, api):
    """It is added under a lead with a role, and is told of both."""
    w = make()
    add_api(w, "chief")
    form = open_form(w, "claude")
    form.name.setText("checker")
    form.copy.setChecked(False)
    form.lead.list.setCurrentText("chief")
    form.duty.list.setCurrentText("Reviewer")
    form.check.click()
    until(lambda: form.state == "ok")
    form.add.click()
    until(lambda: w.outside_form is None)
    agent = load_team()[0][-1]
    assert (agent.name, agent.lead) == ("checker", "chief")
    stage.plays([["say", "Ready."]])
    ask(w, "Look at it")
    idle(w)
    heard = stage.heard[0]["text"]
    assert "chief" in heard and "eview" in heard
    assert rows(w)["checker"].cost == "not measured"


def test_its_program_and_model_can_change(make, stage):
    """It keeps what it knows, and a wrong command changes nothing."""
    w = make()
    page = add(w)
    stage.plays([["say", "First."]], [["say", "Second."]])
    ask(w, "One")
    idle(w)
    session = page.agent.outside.session
    w.change_outside(page.agent)
    form = w.outside_form
    form.command.setText("no-such-program-here")
    check(form, "bad")
    form.command.setText(command("claude"))
    form.model.setText("opus")
    check(form)
    form.add.click()
    until(lambda: w.outside_form is None)
    ask(w, "Two")
    idle(w)
    args = stage.heard[1]["args"]
    assert args[args.index("--model") + 1] == "opus"
    assert args[args.index("--resume") + 1] == session


@BOTH
def test_told_again_who_it_is_after_a_summary(make, stage, kind):
    w = make()
    add(w, "chief", kind)
    page = add(w, kind=kind)
    w.set_lead("builder", "chief")
    stage.plays([["say", "One."]], [["summarize"], ["say", "Two."]])
    for text in ("First", "Second", "Third", "Fourth"):
        ask(w, text)
        idle(w)
    told = ["Your lead is chief" in one["text"] for one in stage.heard]
    assert told == [True, False, True, False]
    assert "It summarized its conversation" in words(page)
    assert "You work with other agents" not in stage.heard[2]["text"]
