"""What an agent writes waits for the end of its turn."""

import time
import types

import pytest
from test_messages import hand, states
from test_messages import post as post

from bear_harness.mail_store import Message


@pytest.fixture
def busy(post):
    """The post, with builder in the middle of a turn."""
    post.backend._runners["builder"] = types.SimpleNamespace(
        chat=object(), turn=object()
    )
    return post


def test_message_waits_for_the_end_of_the_turn(busy):
    busy.send("builder", "tester", "Look at a.vhd")
    assert busy.mail[1].why == "turn" and not busy._due("tester")
    busy.finished("builder", "Done")
    assert busy.mail[1].why == "" and hand(busy, "tester")


def test_silence_counts_from_when_it_went_out(busy):
    busy.send("builder", "tester", "Look at a.vhd")
    busy._asked[1] = time.monotonic() - 9999
    busy._tell_of_silence()
    assert len(busy.mail) == 1
    busy.finished("builder", "Done")
    busy._tell_of_silence()
    assert len(busy.mail) == 1


def test_others_are_not_held_up(busy):
    busy.send("writer", "tester", "Hello")
    busy.add(Message("builder", "tester", "May I?", "request"))
    assert [m.kind for m in busy._due("tester")] == ["request"]
    busy.change(busy.mail[2], "withdrawn")
    assert [m.sender for m in busy._due("tester")] == ["writer"]


def test_problem_holds_it_until_the_turn_goes_on(busy):
    busy.send("builder", "tester", "Look at a.vhd")
    busy.broke("builder", "No reply arrived")
    assert (busy.mail[1].state, busy.mail[1].why) == ("held", "broke")
    busy.finished("builder", "Done")  # the user had the reply read again
    assert busy.mail[1].state == "waits"


def test_another_request_does_not_let_it_out(busy):
    busy.send("builder", "tester", "Look at a.vhd")
    busy.broke("builder", "No reply arrived")
    busy.user_wrote("builder", "Do something else")
    busy.finished("builder", "Done")
    assert busy.mail[1].state == "held"
    busy.let_go([1])
    assert busy._due("tester")


def test_stopped_by_the_user_or_a_lead(busy):
    for who in ("You", "planner"):
        busy.send("builder", "tester", "Look at a.vhd")
        busy.broke("builder", "", who)
    assert {m.why for m in busy.mail.values()} == {"cut"}


def test_answer_that_came_too_early_is_taken_back(busy):
    busy.send("tester", "builder", "Write a.vhd")
    hand(busy, "builder")
    busy.answer("builder", "1", "a.vhd is there")
    assert not busy._due("tester")
    assert busy.take_back("builder") == ["m2 to tester"]
    assert busy.mail[1].state == "sent"
    busy.finished("builder", "I could not write it")
    assert states(busy)[-1] == ("m3", "answer", "waits")
    assert busy.mail[3].text == "I could not write it"
    assert busy.mail[1].state == "answered" and busy._due("tester")


def test_closed_in_the_middle_of_its_turn(busy):
    busy.send("builder", "tester", "Look at a.vhd")
    busy.beat()
    assert busy.mail[1].why == "turn"
    del busy.backend._runners["builder"]
    busy.beat()
    assert (busy.mail[1].state, busy.mail[1].why) == ("held", "cut")
