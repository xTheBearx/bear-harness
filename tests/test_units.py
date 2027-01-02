"""Exercise request processing, project edits and browser helpers."""

from pathlib import Path

import pytest
from conftest import FakeUI

from bear_harness.agent import Agent, shares, shorten
from bear_harness.attach import Part, matches, mentioned
from bear_harness.chat import same_answer
from bear_harness.protocol import (
    ASKED,
    ATTACHED,
    GO_ON,
    IN_PANEL,
    INSTRUCTIONS,
    KNOW_FIRST,
    NOT_SHOWN,
    incomplete,
    is_sample,
    parse,
    parse_reply,
    promises,
    prose,
    unread,
)
from bear_harness.sites import Site
from bear_harness.tools import Change, ToolError


def test_parse_sections_keep_text_exactly():
    text = (
        '@@tool edit_file\n{"path": "a.py"}\n@@old\n    "x\\n"\n\n@@new\n@@ '
        "-1 +1 @@\n@@end\nbye"
    )
    (call,) = parse(text)
    assert not call.error
    assert call.args == {
        "path": "a.py",
        "old": '    "x\\n"\n',
        "new": "@@ -1 +1 @@",
    }
    assert prose("hi\n" + text) == "hi\n\nbye"


@pytest.mark.parametrize(
    "text",
    [
        '@@tool write_file\n{"path": "a"}\n@@content\nhalf',
        "@@tool x\n{bad}\n@@end",
        "@@tool x\n[1]\n@@end",
        "@@tool x\n@@a\n1\n@@a\n2\n@@end",
    ],
)
def test_bad_calls_carry_an_error_and_no_args(text):
    (call,) = parse(text)
    assert call.error and call.args == {}


def test_incomplete_and_block_preference():
    assert incomplete("@@tool x\n{}") and not incomplete("@@tool x\n{}\n@@end")
    assert [
        c.name for c in parse_reply("@@tool a\n@@end", ["@@tool b\n@@end"])
    ] == ["b"]
    assert [c.name for c in parse_reply("@@tool a\n@@end", ["code"])] == ["a"]


def test_samples_in_the_instructions_are_recognised():
    text = INSTRUCTIONS.format(system="Linux", tools="", request="hi")
    calls = parse(text)
    assert [c.name for c in calls] == ["write_file", "edit_file"]
    assert all(is_sample(c) and not c.error for c in calls)
    assert not is_sample(
        parse(
            '@@tool write_file\n{"path": "example.txt"}\n@@content\nx\n@@end'
        )[0]
    )


@pytest.mark.parametrize(
    "text",
    [
        '  @@tool read_file\n  {"path": "a"}\n  @@end',
        '**@@tool read_file**\n{"path": "a"}\n**@@end**',
        "@@tool read_file\n{\u201cpath\u201d: \u201ca\u201d}\n@@end",
    ],
)
def test_untidy_calls_are_understood(text):
    (call,) = parse(text)
    assert (call.name, call.args, call.error) == (
        "read_file",
        {"path": "a"},
        "",
    )
    assert prose(f"Reading.\n~~~~\n{text}\n~~~~\nWait.") == "Reading.\n\nWait."


def test_indented_call_keeps_relative_indentation():
    text = (
        '  @@tool write_file\n  {"path": "a"}\n  @@content\n  if x:\n    y\n '
        "   @@tool z\n  @@end"
    )
    (call,) = parse(text)
    assert call.args["content"] == "if x:\n  y\n  @@tool z"


def test_long_results_keep_the_end_of_command_output():
    text = "start" + "x" * 1000 + "the error"
    assert (
        shorten(text, 300, 7).endswith("the error")
        and shorten(text, 300, 7)[:5] == "start"
    )
    assert "the error" not in shorten(text, 300) and shorten("ab", 3, 7) == "ab"
    log = "\n".join(
        f"line {i}" if i != 40 else "ERROR: no clock" for i in range(1, 101)
    )
    cut = shorten(log, 150, 7)
    assert (
        "with errors in line 40." in cut
        and '{"id": 7, "start": 40, "count": 60}' in cut
    )
    assert shares([10, 500, 300], 400) == [10, 195, 195] and shares(
        [5, 5], 100
    ) == [5, 5]


NAMES = [
    "rtl/uart.vhd",
    "sim/uart.vhd",
    "rtl/counter.vhd",
    "my docs/a b.txt",
    "Makefile",
]


def test_files_named_in_a_request():
    assert mentioned("Fix @rtl/uart.vhd and counter.vhd.", NAMES) == (
        ["rtl/uart.vhd"],
        ["rtl/counter.vhd"],
    )
    assert mentioned(
        'See @"my docs/a b.txt", @makefile and (@counter.vhd).', NAMES
    )[0] == [
        "my docs/a b.txt",
        "Makefile",
        "rtl/counter.vhd",
    ]
    # None of these ask for a file, and a name that fits two files is not
    # guessed at.
    for text in (
        "always @(posedge clk) x",
        "@posedge clk",
        "me@x.com",
        "uart.vhd",
        "new.vhd",
    ):
        assert mentioned(text, NAMES) == ([], [])
    for text, problem in (
        ("@uart.vhd", "could be rtl/uart.vhd, sim/"),
        ("@no.vhd", "no file no"),
    ):
        with pytest.raises(ToolError, match=problem):
            mentioned(text, NAMES)
    assert matches("RTL\\Counter.vhd", NAMES) == ["rtl/counter.vhd"]


def test_chosen_lines_are_found_after_an_edit():
    part = Part(Path("a.vhd"), 2, ["b", "c"])
    assert (
        part.title == "a.vhd, lines 2-3"
        and Part(Path("a.vhd")).title == "a.vhd"
    )
    assert part.find_in(["a", "b", "c"]) == (2, ["b", "c"])
    assert part.find_in(["new", "a", "b", "c"]) == (3, ["b", "c"])  # moved
    assert part.find_in(["a", "B", "c"]) == (2, ["B", "c"])  # changed


class FakeChat:
    own_tools = only_answer = False
    summaries = 0

    def __init__(self, replies, **settings):
        self.site = Site(name="x", url="https://x.example", **settings)
        self.replies, self.sent = list(replies), []
        self.introduced, self.shown, self.switched = True, {}, []

    async def send(self, text):
        assert len(text) <= self.site.max_chars
        self.sent.append(text)

    async def rest(self):
        self.rested = True

    async def get_ready(self, _files):
        """It always is."""

    async def wait_reply(self):
        from bear_harness.chat import Reply

        if isinstance(self.replies[0], Reply):
            return self.replies.pop(0)

        return Reply(self.replies.pop(0), [])


class NoMcp:
    tools = {}


async def test_long_output_can_be_looked_into(project):
    run = (
        "@@tool run_command\n@@command\nseq 1 9000; echo ERROR: bad pin; seq "
        "1 9000\n@@end"
    )
    look = (
        '@@tool read_output\n{"id": 1, "text": "bad pin", "context": 1}\n@@end'
    )
    part = '@@tool read_output\n{"id": 1, "start": 9002, "count": 2}\n@@end'
    chat = FakeChat([run, look + "\n" + part, "Done."])
    await Agent(chat, NoMcp(), project, FakeUI([None])).turn("Run it")
    assert (
        "with errors in line 9002" in chat.sent[1]
        and len(chat.sent[1]) > 10_000
    )
    assert "9001- 9000\n9002: ERROR: bad pin\n9003- 1" in chat.sent[2]
    assert (
        "output 1, lines 9002-9003 of 18003:\nERROR: bad pin\n1" in chat.sent[2]
    )


async def test_files_go_along_with_a_request(project):
    chat, ui = FakeChat(["Ok."] * 5), FakeUI(["no"])
    agent = Agent(chat, NoMcp(), project, ui)
    (project / "a.vhd").write_text("one\ntwo\nthree\n")
    (project / "big.vhd").write_text("line\n" * 5000)
    await agent.turn("Fix @a.vhd")
    assert chat.sent[0] == (
        f"Fix @a.vhd\n\n{ATTACHED}\n\na.vhd, lines 1-3 of 3:\none\ntwo\nthree"
    )
    await agent.turn(
        "Now a.vhd and big.vhd"
    )  # known already, and too big to send unasked
    assert chat.sent[1] == "Now a.vhd and big.vhd"
    (project / "a.vhd").write_text("changed\n")
    chat.switched.append(Change(project / "b", "b", None, b"", [], undone=True))
    await agent.turn("And a.vhd", [Part(project / "a.vhd", 1, ["changed"])])
    first, asked = chat.sent[2].split("\n\n")[:2]
    assert first.startswith(f"{KNOW_FIRST}\nNote: I undid your changes to b")
    assert asked == f"{ASKED}\nAnd a.vhd"
    assert first.endswith("before.") and not chat.switched
    await agent.turn("See @big.vhd")
    assert (
        "The rest of big.vhd did not fit" in chat.sent[3]
        and len(chat.sent[3]) > 11_000
    )
    (project / ".env").write_text("TOKEN=1")
    with pytest.raises(ToolError, match="Nothing was sent"):
        await agent.turn("Use @.env")
    assert len(chat.sent) == 4 and not agent.sent


@pytest.mark.parametrize(
    "text",
    [
        "I'll check the file first, then make the smallest change to "
        "include the current time.",
        "Not yet\u2014I haven\u2019t read the project file. I\u2019ll "
        "check it now.",
        "Sure! Let me take a look at the file you attached.",
        "I will now quickly read a.vhd",
        "I'm going to add the reset.",
        "Checking the file now.",
        "Reading cwd_output.py...",
        "Let's look at it first.",
    ],
)
def test_a_reply_that_only_promises(text):
    assert promises(text)


@pytest.mark.parametrize(
    "text",
    [
        "I created pi.py. It prints 3.14.",
        "Done. Let me know if you want more digits.",
        "It is done. I'll add a testbench if you like.",
        "Once you press Allow, I'll make the change.",
        "I'll need the clock's frequency. Which one is it?",
        "Tell me the name and I'll create it.",
        "I'll be happy to help.",
        "Adding a reset fixed the problem.",
        "The process will check the reset first.",
        "I'll add a counter. " + "It counts the clock edges. " * 30,
        "",
    ],
)
def test_a_reply_that_is_finished(text):
    assert not promises(text)


async def test_an_ai_that_only_promises_is_asked_once(project):
    look = '@@tool read_file\n{"path": "a.txt"}\n@@end'
    (project / "a.txt").write_text("hi\n")
    chat, ui = (
        FakeChat(["I'll check it.", look, "Now I'll fix it.", "Done."]),
        FakeUI(),
    )
    await Agent(chat, NoMcp(), project, ui).turn("Fix it")
    assert (
        chat.sent[1] == chat.sent[3] == GO_ON
        and "hi" in chat.sent[2]
        and chat.rested
    )
    assert "asked to do it now ok" in ui.output

    chat = FakeChat(["I'll check it."] * 3)
    with pytest.raises(ToolError, match="even when asked again"):
        await Agent(chat, NoMcp(), project, FakeUI()).turn("Fix it")
    assert chat.sent == ["Fix it", GO_ON] and chat.rested

    chat = FakeChat(["", ""])
    with pytest.raises(ToolError, match="answers nothing"):
        await Agent(chat, NoMcp(), project, FakeUI()).turn("Fix it")


def test_text_the_page_did_not_show_is_never_used():
    whole = '@@tool write_file\n{"path": "a"}\n@@content\nx\n@@end'
    text = whole.replace("x\n", "x\n@@cut 340\ny\n") + "\n" + whole
    first, second = parse(text)
    assert "could not be read" in first.error and not first.args
    assert second.args == {"path": "a", "content": "x"} and not second.error
    # With the end missing as well, waiting for more would not help.
    assert (
        not incomplete(text[: text.index("@@end")])
        and unread(text)
        and not unread(whole)
    )
    assert prose("Look:\n@@cut 90").endswith(
        "(The website does not show the rest of this text.)"
    )
    assert (
        parse(whole.replace("x\n", "@@cut it\n"))[0].args["content"]
        == "@@cut it"
    )


async def test_an_answer_in_a_panel_or_partly_shown_is_asked_for_once(project):
    from bear_harness.chat import Reply

    for reply, message, problem in (
        (
            Reply("Here it is.", [], panel="entity a is"),
            IN_PANEL,
            "Turn that feature off",
        ),
        (Reply("Here:\n@@cut 90", []), NOT_SHOWN, "Ask for smaller changes"),
    ):
        chat = FakeChat([reply, "It was an example."])
        await Agent(chat, NoMcp(), project, FakeUI()).turn("Show me")
        assert chat.sent == ["Show me", message]
        chat = FakeChat([reply, reply])
        with pytest.raises(ToolError, match=problem):
            await Agent(chat, NoMcp(), project, FakeUI()).turn("Show me")


def test_a_touched_up_answer_is_not_a_new_one():
    look, name = (
        '@@tool read_file\n{"path": "a.vhd"}\n@@end',
        "Second Opinion\n\n",
    )
    assert same_answer(name + look, name + "Gemma 4 31B\n\n" + look)
    assert not same_answer(name + look, name + look.replace("a.vhd", "b.vhd"))
    assert not same_answer("I'll check it.", look) and not same_answer("", look)
    assert same_answer(
        "It prints the folder.", "Gemma 4 31B\nIt prints the folder."
    )
    assert not same_answer(
        name + "It prints the folder.", name + "It prints a name."
    )


async def test_attachment_budget_keeps_an_explicit_file_once(project):
    path = project / "item.vhd"
    path.write_text("abc\ndef\nghi\n")
    agent = Agent(FakeChat([]), NoMcp(), project, FakeUI())
    result = await agent._attached("@item.vhd", [Part(path)], 107)
    assert result.count("item.vhd, lines") == 1
    assert "abc\ndef" in result and "ghi" not in result
    assert "did not fit" in result
    assert not agent._showing
    # A partial send must leave the complete file eligible for next time.
    complete = await agent._attached("look at item.vhd", [], 1000)
    assert "ghi" in complete
    assert agent._showing == {"item.vhd": "abc\ndef\nghi"}


def test_unfinished_call_does_not_contaminate_next_call():
    first, second = parse(
        "@@tool edit_file\n@@old\nstray\n@@old\n@@cut 20\n"
        '@@tool read_file\n{"path":"a.vhd"}\n@@end'
    )
    assert first.name == "edit_file" and not first.args
    assert "could not be read" in first.error
    assert second.name == "read_file" and not second.error
    assert second.args == {"path": "a.vhd"}


def test_duplicate_sections_discard_every_argument():
    (call,) = parse(
        '  @@tool write_file\n  {"path":"a"}\n  @@content\n  hello\n'
        "  @@content\n  goodbye\n  @@end"
    )
    assert call.error == "@@content appears twice."
    assert not call.args
