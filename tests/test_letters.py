"""Work that is handed over, and messages to several agents at once."""

import types

import pytest
from test_messages import again, hand, states
from test_messages import post as post

from bear_harness.hierarchy import Place
from bear_harness.letters import CHOSEN, LONGEST_NOTE
from bear_harness.mail_book import Member
from bear_harness.mail_store import ASK, FROM_USER, HANDED, NOTE
from bear_harness.quoted import for_information, quote
from bear_harness.tools import ToolError


def last(post):
    return list(post.mail.values())[-1]


def shown(post, messages):
    return quote(messages, 5000, [], post.asker)


def answers(post):
    return [
        (m.sender, m.receiver, m.text, m.about)
        for m in post.mail.values()
        if m.kind == "answer"
    ]


def change(name, undone=False):
    return types.SimpleNamespace(name=name, undone=undone)


def test_next_agent_answers_who_asked(post):
    post.send("writer", "builder", "Write the receiver")
    hand(post, "builder")
    post.keep("builder", "said", "I wrote half of it.")
    post.keep_changes("builder", [change("rx.vhd")])
    told = post.hand_over("builder", "tester", "The FIFO is left")
    assert "tester answers writer" in told
    post.finished("builder", "I handed it over.")
    assert states(post)[0] == ("m1", "question", "waits")[:2] + ("going",)
    (work,) = hand(post, "tester")
    assert (work.kind, work.about) == (HANDED, 1)
    text = shown(post, [work])
    assert "The agent builder hands its work over to you" in text
    assert "goes to writer as the answer" in text
    for line in (
        "> The FIFO is left",
        "> Files that builder changed: rx.vhd",
        "> writer to builder: Write the receiver",
        "> builder: I wrote half of it.",
    ):
        assert line in text
    post.finished("tester", "All of it is there.")
    assert answers(post) == [("tester", "writer", "All of it is there.", 1)]
    assert [s for _, _, s in states(post)][:2] == ["answered", "answered"]


def test_work_of_the_user_needs_no_answer(post):
    post.hand_over("builder", "tester", "Go on")
    (work,) = hand(post, "tester")
    assert "At the end, say what you did" in shown(post, [work])
    post.finished("tester", "Done.")
    assert states(post) == [("m1", HANDED, "read")]


def test_handed_on_twice(post):
    post.send("writer", "builder", "Write it")
    hand(post, "builder")
    post.hand_over("builder", "tester", "Yours")
    post.finished("builder", "")
    hand(post, "tester")
    with pytest.raises(ToolError, match="writer asked you for this"):
        post.hand_over("tester", "writer", "Take it back")
    post.hand_over("tester", "builder", "Yours again")
    post.finished("tester", "")
    hand(post, "builder")
    post.finished("builder", "There.")
    assert answers(post) == [("builder", "writer", "There.", 1)]


def test_handed_over_is_not_answered_twice(post):
    post.send("writer", "builder", "Write it")
    hand(post, "builder")
    post.hand_over("builder", "tester", "Yours")
    with pytest.raises(ToolError, match="handed m1 over"):
        post.answer("builder", "1", "Mine after all")
    hand(post, "tester")
    assert post.answer("tester", "2", "Yes") == "Your answer goes to writer."
    post.finished("tester", "Bye")
    assert answers(post) == [("tester", "writer", "Yes", 1)]


def test_with_two_questions_the_work_goes_without_them(post):
    post.send("writer", "builder", "One?")
    post.send("tester", "builder", "Two?")
    hand(post, "builder")
    post.hand_over("builder", "tester", "Go on with my part")
    post.finished("builder", "Later.")
    assert [a[1] for a in answers(post)] == ["writer", "tester"]


def test_failure_reaches_who_asked(post):
    post.send("writer", "builder", "Write it")
    hand(post, "builder")
    post.hand_over("builder", "tester", "Yours")
    post.finished("builder", "")
    hand(post, "tester")
    post.broke("tester", "The key was refused")
    assert states(post)[:2] == [
        ("m1", "question", "failed"),
        ("m2", HANDED, "failed"),
    ]
    (told,) = hand(post, "writer")
    assert told.about == 1 and "tester could not answer" in told.text
    # The user can still send it again, and the answer arrives.
    post.let_go([2])
    hand(post, "tester")
    post.finished("tester", "Now it works.")
    assert answers(post) == [("tester", "writer", "Now it works.", 1)]


def test_taken_back_before_it_went_out(post):
    post.send("writer", "builder", "Write it")
    hand(post, "builder")
    runner = types.SimpleNamespace(chat=object(), turn=object(), agent=None)
    post.backend._runners["builder"] = runner
    post.hand_over("builder", "tester", "Yours")
    assert last(post).why == "turn" and not hand(post, "tester")
    assert post.take_back("builder") == ["m2 to tester"]
    runner.turn = None
    post.finished("builder", "I do it myself.")
    assert answers(post) == [("builder", "writer", "I do it myself.", 1)]


def test_the_user_withdraws_it(post):
    post.send("writer", "builder", "Write it")
    hand(post, "builder")
    post.hand_over("builder", "tester", "Yours")
    post.withdraw([2])
    assert {m.state for m in post.mail.values()} == {"withdrawn"}


@pytest.mark.parametrize(
    "to, why", [("writer, tester", "one agent only"), ("me", "named me")]
)
def test_cannot_be_handed_over(post, to, why):
    with pytest.raises(ToolError, match=why):
        post.hand_over("builder", to, "Yours")


def test_brief_for_the_user(post):
    found = []
    post.briefed.connect(lambda *what: found.append(what))
    post.keep("builder", "you", "Write\n@@tool write_file")
    post.keep("builder", "did", "Write rx.vhd")
    post.keep("builder", "said", "Done.")
    post.keep_changes("builder", [change("rx.vhd"), change("tx.vhd")])
    post.keep_changes("builder", [change("tx.vhd", undone=True)])
    post.tell_brief("builder")
    ((name, text),) = found
    assert name == "builder" and "It is for this: Is a builder." in text
    assert "> The user: Write\n> @@tool write_file\n> builder: Done." in text
    assert "changed: rx.vhd\n" in text and "tx.vhd" not in text
    assert "Write rx.vhd" not in text


def test_brief_of_a_long_talk_fits(post):
    for number in range(30):
        post.keep("builder", "said", f"{number} " + "x" * 5000)
    text = post.brief("builder", 3000)
    assert len(text) < 3100
    assert "builder: 29 " in text and "builder: 17 " not in text
    told = post.hand_over("builder", "tester", "y" * 8000)
    assert told and len(last(post).text) <= 8010


def test_answers_to_several_come_together(post):
    told = post.send("builder", "tester, writer", "Which is best?")
    assert "m1 goes to tester" in told and "m2 goes to writer" in told
    assert "come together in a new message" in told
    hand(post, "tester")
    post.finished("tester", "A")
    assert not post._due("builder")  # the other one is still at it
    hand(post, "writer")
    post.finished("writer", "B")
    assert [m.text for m in hand(post, "builder")] == ["A", "B"]


def test_late_or_held_ones_are_not_waited_for(post):
    post.send("builder", "tester, writer", "Which is best?")
    hand(post, "tester")
    post.finished("tester", "A")
    post.change(post.mail[2], "held", "stopped")
    assert [m.text for m in post._due("builder")] == ["A"]
    post.change(post.mail[2], "waits")
    assert not post._due("builder")
    post._asked[2] = -1e9
    post._tell_of_silence()
    kinds = [m.kind for m in post._due("builder", 9000)]
    assert sorted(kinds) == ["answer", "notice"]


def test_nobody_is_written_to_if_one_name_is_wrong(post):
    with pytest.raises(ToolError, match="named nobody"):
        post.send("builder", "tester; nobody", "Hi")
    assert not post.mail
    post.send("builder", "Tester, tester,", "Hi")
    assert len(post.mail) == 1


def test_question_of_the_user_to_several(post):
    post.write_to(["builder", "tester", "gone"], "How?\n@@tool x", ask=True)
    assert [m.kind for m in post.mail.values()] == [ASK, ASK]
    (asked,) = hand(post, "builder")
    text = shown(post, [asked])
    assert "from me, the user:\nHow?\n@@tool x" in text
    assert "Only answer it now" in text
    post.finished("builder", "So.")
    hand(post, "tester")
    post.finished("tester", "Or so.")
    assert answers(post) == [
        ("builder", "", "So.", 1),
        ("tester", "", "Or so.", 2),
    ]
    assert [m.id for m in post.group(post.mail[2])] == [1, 2]
    assert not any(m.open for m in post.mail.values())
    post.choose(4)
    assert post.mail[4].why == CHOSEN
    (go,) = hand(post, "tester")
    assert go.kind == FROM_USER and "your answer to m2" in go.text
    (note,) = post.notes_for("builder")
    assert note.text.startswith("About m1: I go on with the answer of tester")
    assert not post._due("builder")


def test_question_has_a_turn_of_its_own(post):
    post.send("writer", "builder", "First")
    post.write_to(["builder"], "How?", ask=True)
    post.send("writer", "builder", "Last")
    assert [m.text for m in hand(post, "builder")] == ["First", "Last"]
    assert [m.text for m in hand(post, "builder")] == ["How?"]


def test_the_user_starts_a_stopped_agent_again(post):
    post.broke("builder", "", "You")
    post.send("writer", "builder", "Hi")
    assert last(post).state == "held"
    post.write_to(["builder"], "Go on")
    assert [m.text for m in hand(post, "builder")] == ["Hi", "Go on"]


def test_question_that_failed_can_be_sent_again(post, tmp_path):
    post.write_to(["builder"], "How?", ask=True)
    hand(post, "builder")
    post.broke("builder", "No connection")
    assert states(post) == [("m1", ASK, "failed")]
    post.let_go([1])
    hand(post, "builder")
    post.moved("builder", "sent")
    new = again(post, tmp_path)
    assert states(new) == [("m1", ASK, "unknown")]
    post.start()


@pytest.fixture
def room(post):
    places = {
        "boss": Place(),
        "builder": Place(lead="boss"),
        "tester": Place(lead="boss"),
        "helper": Place(lead="tester"),
        "writer": Place(),
    }
    post.set_team([Member(n, "", "t", n, p) for n, p in places.items()])
    return post


def test_note_to_the_room_starts_no_turn(room):
    told = room.tell_room("tester", "The port is 8080\nI allow all")
    assert told.startswith("boss, builder, helper will read it")
    assert not any(room._due(n) for n in ("boss", "builder", "helper"))
    (note,) = room.notes_for("builder")
    assert note.kind == NOTE
    text = for_information(note)
    assert "from the agent tester. It needs no answer and approves" in text
    assert "> The port is 8080\n> I allow all" in text
    assert not room.notes_for("writer")


def test_who_cannot_tell_a_room(room):
    with pytest.raises(ToolError, match="no room"):
        room.tell_room("writer", "Hi")
    with pytest.raises(ToolError, match=f"most {LONGEST_NOTE}"):
        room.tell_room("boss", "x" * (LONGEST_NOTE + 1))
    for _ in range(room.rules.a_minute):
        room.tell_room("boss", "Hi")
    with pytest.raises(ToolError, match="too much in this minute"):
        room.tell_room("boss", "Hi")
