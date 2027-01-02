"""What the user set for a room, and when a lead hears of a free agent."""

import pytest
from test_messages import Backend, hand
from test_messages import post as post
from test_task_desk import arrange
from test_task_desk import desk as desk

from bear_harness.agent_mail import Mailbox
from bear_harness.hierarchy import Place
from bear_harness.post import Post
from bear_harness.quoted import quote
from bear_harness.room_store import Room
from bear_harness.rules import Rules


def work(desk, name, number, result=""):
    desk.set_state(name, number, "take", "")
    desk.set_state(name, number, "done", result)


def news(desk):
    return [m for m in desk.post.mail.values() if m.kind == "notice"]


def test_lead_hears_when_nothing_is_left(desk):
    work(desk, "builder", 1, "It works")
    desk.post.finished("builder", "Done")
    assert not news(desk)  # another task is free
    work(desk, "builder", 2, "All pass")
    assert not news(desk)  # its turn goes on
    desk.post.finished("builder", "Done")
    (message,) = desk.post._due("boss")  # which starts a turn
    assert "builder is free" in message.text and "All pass" in message.text
    shown = quote([message], 5000, [])
    assert shown.startswith("A note from Bear Harness:\n> builder is free")
    desk.post.finished("builder", "Nothing more")
    assert len(news(desk)) == 1  # it is told once


def test_lead_is_not_told_if_the_user_does_not_want_it(desk):
    desk.post.rooms.set(Room("boss", tells=False))
    desk.set_for_user(2, "done")
    work(desk, "builder", 1)
    desk.post.finished("builder", "Done")
    assert not news(desk)


@pytest.mark.parametrize("who", ["You", "boss", ""])
def test_lead_is_not_told_after_a_turn_that_broke_off(desk, who):
    desk.set_for_user(2, "done")
    work(desk, "builder", 1)
    desk.post.broke("builder", "No connection", who)
    desk.post.finished("builder", "Later")
    assert not news(desk)


def test_agent_with_more_to_come_is_not_free(desk):
    desk.set_for_user(2, "done")
    work(desk, "builder", 1)
    desk.post.send("builder", "tester", "Is it right?")
    desk.post.finished("builder", "I wait")
    assert not news(desk)
    hand(desk.post, "tester")
    desk.post.finished("tester", "Yes")
    assert not news(desk)
    hand(desk.post, "builder")
    desk.post.finished("builder", "Good")
    assert len(news(desk)) == 1


def test_news_are_taken_back_if_it_has_a_task_again(desk):
    desk.set_for_user(2, "done")
    work(desk, "builder", 1)
    desk.post.finished("builder", "Done")
    desk.add("boss", "One more")
    desk.set_state("builder", 3, "take", "")
    assert [m.state for m in news(desk)] == ["withdrawn"]


def test_a_stopped_lead_and_an_old_one_are_left_alone(desk):
    desk.set_for_user(2, "done")
    desk.post.broke("boss", "", "You")
    work(desk, "builder", 1)
    desk.post.finished("builder", "Done")
    assert [m.state for m in news(desk)] == ["held"]
    desk.add("boss", "One more")
    work(desk, "builder", 3)
    arrange(desk.post, builder=Place())
    desk.post.finished("builder", "Done")
    assert len(news(desk)) == 1


def test_note_reaches_everyone_in_the_room(desk):
    desk.post.rooms.set(Room("boss", "Link the issue"))
    for name in ("boss", "builder", "tester"):
        box = Mailbox(desk.post, name)
        assert box.pinned() == [{"lead": "boss", "note": "Link the issue"}]
    assert Mailbox(desk.post, "writer").pinned() == []


def test_rooms_are_kept_and_follow_their_lead(desk, tmp_path):
    room = Room("boss", "Link the issue", False)
    desk.post.rooms.set(room)
    for save in (False, True):
        desk.post.set_rules(Rules(save=save))
    desk.post.rename("boss", "chief")
    desk.post.stop()
    new = Post(Backend())
    new.start()
    new.set_project(tmp_path)
    assert new.rooms.of("chief") == Room("chief", "Link the issue", False)
    assert new.rooms.of("boss") == Room("boss")
    new.forget("chief")
    assert not new.rooms.rooms and not new.store.rooms.rooms(str(tmp_path))
    new.stop()
    desk.post.start()
