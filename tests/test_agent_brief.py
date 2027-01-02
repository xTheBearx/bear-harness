"""What an agent is told first, and when it is told all of it again."""

import pytest
from test_leads import Lead, lead_agent
from test_leads import team as team

from bear_harness.agent_brief import AGAIN_AFTER
from bear_harness.protocol import INSTRUCTIONS, WITH_OWN_TOOLS
from bear_harness.room_store import Room

DECLINED = "If something is declined, do not try it another way."
WHO = ("You are builder, and other", "Your lead is planner", "Write VHDL")


@pytest.fixture
def builder(team, tmp_path):
    chat = Lead(*["Done."] * 30)
    agent = lead_agent(team, "builder", chat, tmp_path)
    agent.role = "Write VHDL"
    return agent


def briefed(text):
    found = [part in text for part in WHO]
    assert len(set(found)) == 1, text
    return found[0]


async def test_told_again_after_some_requests(builder):
    for _ in range(2 * AGAIN_AFTER + 1):
        await builder.turn("Hi")
    sent = builder.chat.sent
    told = [n for n, text in enumerate(sent) if briefed(text)]
    assert told == [0, AGAIN_AFTER, 2 * AGAIN_AFTER]
    assert sent[1] == "Hi"


async def test_told_again_after_a_summary(builder):
    await builder.turn("Hi")
    builder.chat.summaries += 1
    await builder.turn("Hi")
    await builder.turn("Hi")
    assert list(map(briefed, builder.chat.sent)) == [True, True, False]


async def test_told_again_if_it_did_not_arrive(builder):
    await builder.turn("Hi")
    builder.chat.summaries += 1
    send, builder.chat.send = builder.chat.send, None
    builder.chat.take_back = lambda: None
    with pytest.raises(TypeError):
        await builder.turn("Lost")
    builder.chat.send = send
    await builder.turn("Hi")
    assert briefed(builder.chat.sent[-1])


async def test_told_later_if_there_is_no_room(builder):
    await builder.turn("Hi")
    builder.chat.summaries += 1
    await builder.turn("x" * builder.chat.site.max_chars)
    await builder.turn("Hi")
    assert list(map(briefed, builder.chat.sent)) == [True, False, True]


async def test_new_conversation_is_told_all(builder):
    """An outside program can lose its conversation in the middle."""
    await builder.turn("Hi")
    builder.chat.introduced = False
    await builder.turn("Hi")
    assert briefed(builder.chat.sent[-1])


async def test_pinned_note_is_told_when_it_changes(team, builder):
    await builder.turn("Hi")
    team.post.rooms.set(Room("planner", "Link {the} issue"))
    await builder.turn("Hi")
    await builder.turn("Hi")
    assert "room of planner" in builder.chat.sent[1]
    assert "Link {the} issue" in builder.chat.sent[1]
    assert builder.chat.sent[2] == "Hi"


@pytest.mark.parametrize("new", [True, False])
async def test_the_request_has_a_heading_of_its_own(builder, new):
    builder.chat.introduced = not new
    await builder.turn("Invert q")
    before, _, request = builder.chat.sent[0].partition("The user's request:\n")
    assert request == "Invert q"
    notes = before.partition("What you have to know first:\n")[2]
    assert all(part in notes for part in WHO)


def test_both_kinds_of_agents_hear_who_decides():
    for text in (INSTRUCTIONS, WITH_OWN_TOOLS):
        assert DECLINED in text
        assert "to the user, or to the agent that leads you, who allows" in text
