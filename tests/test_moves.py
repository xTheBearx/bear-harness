"""Notes to agents when one of them gets another lead."""

import types

import pytest
from test_messages import hand
from test_messages import post as post

from bear_harness.agent_mail import Mailbox
from bear_harness.mail_store import NOTE, Message
from bear_harness.message_card import reason
from bear_harness.roles import ROLES, known_for, listed, role_problem, told_role


def waiting(post, name):
    return [m.text for m in post.notes_for(name)]


def test_all_three_are_told_and_nobody_has_to_answer(post):
    post.lead_changed("builder", "tester", "writer", False)
    (joined,) = waiting(post, "writer")
    (left,) = waiting(post, "tester")
    (moved,) = waiting(post, "builder")
    assert joined.startswith("builder reports to you from now on.")
    assert "Is a builder" in joined
    assert "writer leads it now" in left
    assert "You report to writer from now on, and not to tester" in moved
    assert not any(post._due(n) for n in ("builder", "writer", "tester"))
    assert not post._in_a_row and not post._just_sent("")
    note = post.notes_for("writer")[0]
    assert note.kind == NOTE and "what writer gets next" in reason(note)


def test_new_one_and_the_user(post):
    post.lead_changed("builder", "", "writer", True)
    assert waiting(post, "writer") and not waiting(post, "builder")
    post.lead_changed("builder", "writer", "", False)
    assert not waiting(post, "writer")  # it never knew
    (moved,) = waiting(post, "builder")
    assert "You report to me, the user," in moved and "not to writer" in moved


def test_moves_that_cancel_each_other_are_not_told(post):
    post.lead_changed("builder", "tester", "writer", False)
    post.lead_changed("builder", "writer", "tester", False)
    assert not any(waiting(post, n) for n in ("builder", "writer", "tester"))
    assert {m.state for m in post.mail.values()} == {"withdrawn"}


def test_only_the_last_of_two_moves_is_told(post):
    post.lead_changed("builder", "", "writer", False)
    post.lead_changed("builder", "writer", "tester", False)
    (moved,) = waiting(post, "builder")
    assert "You report to tester" in moved and "writer" not in moved
    assert waiting(post, "tester") and not waiting(post, "writer")


def test_read_note_is_followed_by_another(post):
    post.lead_changed("builder", "", "writer", False)
    mailbox = Mailbox(post, post.member("writer").driver)
    mailbox.read([m.id for m in mailbox.notes()])
    assert not mailbox.notes()
    post.lead_changed("builder", "writer", "", False)
    assert "The user leads it now" in waiting(post, "writer")[0]


def test_note_goes_on_waiting_when_its_reader_is_stopped(post):
    post.lead_changed("builder", "", "writer", False)
    post.backend._runners["writer"] = types.SimpleNamespace(
        chat=object(), turn=object()
    )
    post.broke(post.member("writer").driver, "", "You")
    assert waiting(post, "writer")
    post.send("tester", "builder", "Hello")
    assert hand(post, "builder")  # other messages are not held up


def test_agent_that_is_gone(post):
    post.lead_changed("builder", "", "writer", False)
    post.forget("builder")
    assert not waiting(post, "writer")


def test_notes_do_not_outlive_the_program(post, tmp_path):
    post.add(Message("", "writer", "builder reports to you", NOTE))
    post.project = ""
    post.set_project(tmp_path)
    assert not waiting(post, "writer")


@pytest.mark.parametrize("role", [*ROLES, "You keep the change log."])
def test_role_allows_nothing(role):
    told = told_role(role)
    assert told.startswith("Your role: ") and "allows nothing" in told
    assert known_for(role, "Reads") and listed(role, "Reads")


def test_words_for_roles():
    assert told_role("") == "" and known_for("", "") == ""
    assert known_for("Tester", "Runs\nit") == "tester; Runs it"
    assert listed("Tester", "") == "Tester" and listed("", "Runs") == "Runs"
    assert len(listed("x" * 200, "")) == 24
    assert role_problem("x" * 301) and not role_problem("x" * 300)
