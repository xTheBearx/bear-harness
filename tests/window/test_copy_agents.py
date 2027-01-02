"""What agents with a copy of the project are told, and what they may do."""

import json

from bear_harness.mail_store import FROM_USER
from bear_harness.sites import copies_home
from bear_harness.team import load_team

from .support import NEW, OLD, asked_of, call, edit, idle, until
from .test_agent_mail import mail, tell
from .test_api_agents import add, ask
from .test_leads_window import deciding
from .test_side_by_side import words


def test_switching_it_off_keeps_the_copy(changed, api, project):
    w, page = changed
    about = w.assistant.about
    assert about.copy.own.isChecked()
    about.copy.own.click()
    assert not page.agent.own_copy and not load_team()[0][0].own_copy
    api.replies += [edit(new="  q <= '0';"), "Done."]
    w.send("Set q to zero")
    approval = until(lambda: page.conversation.approval)
    assert approval.title == "Change a.vhd?"
    assert "You work in the project folder itself now" in asked_of(api, -1)
    w._allow(approval)
    idle(w)
    assert b"q <= '0';" in (project / "a.vhd").read_bytes()
    assert w.copies[page.agent.copy_id].changed == ("a.vhd",)
    assert about.copy.look.isVisibleTo(about)
    about.copy.own.click()
    assert load_team()[0][0].own_copy


def test_no_edit_of_the_project_if_no_copy_can_be_made(
    coder, api, project, monkeypatch
):
    w, page = coder
    shelf = until(lambda: w.backend.copies.shelf)
    shelf.close()  # so Git is stopped at once
    api.replies.append(edit())
    until(lambda: w.assistant.send_button.isEnabled())
    w.send("Invert q")
    until(lambda: "Git could not make the copy" in words(page))
    idle(w)
    assert (project / "a.vhd").read_bytes() == OLD and not api.asked
    assert w.assistant.ask.toPlainText() == "Invert q"


def test_news_of_the_project_reach_the_agent(changed, api, project):
    w, page = changed
    (project / "c.vhd").write_text("c\n")
    api.replies.append("Seen.")
    ask(w, "Go on")
    told = asked_of(api)
    assert "changed in the project, and now in your copy too: c.vhd" in told
    assert (w.copies[page.agent.copy_id].folder / "c.vhd").exists()
    assert "Brought its copy up to date: c.vhd" in words(page)


def test_a_helper_looks_into_the_copy(changed, api, project):
    w, page = changed
    helper = add(w, "helper")
    api.replies += [
        call("copy_changes", agent="coder"),
        call("look_in_copy", agent="coder", path="a.vhd"),
        call("look_in_copy", agent="coder", text="not d"),
        call("look_in_copy", agent="project", path="a.vhd"),
        call("read_file", path="a.vhd"),
        call("look_in_copy", agent="nobody"),
        "It is fine.",
    ]
    ask(w, "Review what coder did")
    told = [asked_of(api, n) for n in range(-7, 0)]
    assert "These agents work in copies of their own: coder." in told[0]
    assert "-  q <= d;" in told[1] and "+  q <= not d;" in told[1]
    assert "q <= not d;" in told[2] and "q <= not d;" in told[3]
    assert "q <= d;" in told[4] and "q <= d;" in told[5]
    assert "There is no agent named nobody" in told[6]
    assert "See what coder changed in its copy" in words(helper)


def test_secrets_in_a_copy_are_asked_for(changed, api):
    w, page = changed
    root = w.copies[page.agent.copy_id].folder
    (root / "secrets.txt").write_text("hunter2\n")
    helper = add(w, "helper")
    api.replies += [
        call("copy_changes", agent="coder"),
        call("look_in_copy", agent="coder", path="secrets.txt"),
        "I may not see it.",
    ]
    until(lambda: w.assistant.send_button.isEnabled())
    w.send("Review what coder did")
    approval = until(lambda: helper.conversation.approval)
    assert "secrets.txt" in approval.title and approval.kind == "secret"
    w._decline(approval, "")
    idle(w)
    assert "may hold secrets: secrets.txt" in asked_of(api, -2)
    assert all("hunter2" not in json.dumps(one) for one in api.asked)


def test_a_lead_decides_for_the_copy_only(changed, api, project):
    """What a lead allows is in the copy. The user still brings it in."""
    w, page = changed
    lead = add(w, "boss")
    w.put_under("coder", "boss")
    assert lead.agent.rights.edits
    w.use_page(page)
    api.replies += [edit("end;", "end; -- x"), deciding(), "Decided.", "Done."]
    until(lambda: w.assistant.send_button.isEnabled())
    w.send("Add a comment")
    until(lambda: any(d.decider == "boss" for d in w.decisions))
    idle(w)
    asked = w.decisions[-1]
    assert asked.title == "Change a.vhd in the copy of coder?"
    assert (project / "a.vhd").read_bytes() == OLD


def test_work_is_handed_over_with_its_copy(changed, api, project):
    w, page = changed
    other = add(w, "other")
    number = page.agent.copy_id
    w.hand_over("coder")
    window = w.handing
    until(lambda: window.ready)
    assert window.copy.isChecked()
    assert "changed in its own copy: a.vhd" in window.text.toPlainText()
    api.replies.append("I go on.")
    window.hand.click()
    until(lambda: [m for m in mail(w) if m.kind == FROM_USER and not m.open])
    idle(w)
    assert other.agent.copy_id == number and other.agent.own_copy
    assert page.agent.copy_id not in ("", number)
    assert "You work in the same copy of the project now" in asked_of(api)
    assert w.owner_of(number) == "other"
    until(lambda: w.copies[number].agent == "other")


def test_messages_still_reach_an_agent_with_a_copy(changed, api, server):
    w, page = changed
    helper = add(w, "helper")
    api.replies += [tell("coder", "What did you do?"), "Asked.", "I inverted q"]
    api.replies.append("Thanks.")
    ask(w, "Ask coder")
    until(lambda: len(mail(w)) == 2 and not w.agents_busy)
    assert "I inverted q" in words(helper)


def test_allowing_all_edits_counts_for_the_copy_only(changed, api, project):
    w, page = changed
    api.replies += [edit("end;", "end; -- x"), "Done."]
    w.send("Add a comment")
    w._always(until(lambda: page.conversation.approval))
    idle(w)
    api.replies += [edit("end; -- x", "end; -- y"), "Done."]
    ask(w, "Another one")  # is not asked about
    w.set_own_copy(page.agent, False)
    api.replies += [edit(), "Done."]
    w.send("And now in the project")
    approval = until(lambda: page.conversation.approval)
    assert approval.title == "Change a.vhd?"
    w._decline(approval, "")
    idle(w)
    assert (project / "a.vhd").read_bytes() == OLD


def test_git_waits_only_for_agents_in_the_project(changed, api):
    w, page = changed
    for own in (True, False):
        w.set_own_copy(page.agent, own)
        api.replies += [edit("end;", "end; -- x"), "Done."]
        until(lambda: w.assistant.send_button.isEnabled())
        w.send("Add a comment")
        approval = until(lambda: page.conversation.approval)
        assert w.agents_busy and w.project_in_use is not own
        w._decline(approval, "")
        idle(w)


def test_a_command_runs_in_the_copy(changed, api, project):
    w, page = changed
    api.replies += [
        call("run_command", command="echo made > made.txt"),
        call("run_command", command=f"echo x > {project}/out.txt"),
        "Done.",
    ]
    w.send("Make a file")
    approval = until(lambda: page.conversation.approval)
    assert approval.title == "Run this command in the copy of coder?"
    assert approval.kind == "command"
    w._allow(approval)
    other = until(
        lambda: (
            page.conversation.approval is not approval
            and page.conversation.approval
        )
    )
    assert other.kind == "outside"  # so no lead may allow it
    w._decline(other, "")
    idle(w)
    assert not (project / "made.txt").exists()
    until(lambda: "made.txt" in w.copies[page.agent.copy_id].changed)


def test_an_edit_stays_in_the_copy(coder, api, project):
    w, page = coder
    api.replies += [edit(), "I changed my copy."]
    until(lambda: w.assistant.send_button.isEnabled())
    w.send("Invert q")
    approval = until(lambda: page.conversation.approval)
    assert approval.title == "Change a.vhd in the copy of coder?"
    copy = approval.change[0]
    assert copy.is_relative_to(copies_home())
    w._allow(approval)
    idle(w)
    assert copy.read_bytes() == NEW
    assert (project / "a.vhd").read_bytes() == OLD
    told = asked_of(api, 0)
    assert "You work in your own copy of this project." in told
    assert "Made its own copy of the project" in words(page)
    until(lambda: w.copy_news(page.agent) == "1 file to bring in")
    row = next(r for r in w._agent_rows() if r.name == "coder")
    assert row.cells()[2] == "✓ Ready. 1 file to bring in"
    # It is told once where it works.
    api.replies.append("Yes.")
    ask(w, "Is it done?")
    assert "your own copy" not in asked_of(api)
