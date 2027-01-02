"""Read long replies, continuation prompts and formatted code."""

import json

import pytest
from PySide6.QtWidgets import QLabel

from bear_harness.sites import load_site

from .support import EDIT, js, log_text, spin, teach, until

LONG = "\n".join(f"  x({n}) <= '1';" if n % 5 else "" for n in range(1, 120))
WRITE_LONG = (
    f'~~~~\n@@tool write_file\n{{"path": "long.vhd"}}\n@@content\n{LONG}\n'
    f"@@end\n~~~~\n"
)


@pytest.mark.parametrize("mode", ["editor", "panel", "panel&editor"])
def test_code_in_an_editor_or_a_panel_is_read_in_full(
    make, server, project, mode
):
    w = make("?" + mode)
    teach(w, server)
    server.replies += [
        "Here is the file.\n" + WRITE_LONG + "Tell me what you think.",
        "Done.",
    ]
    w.send("write it")
    until(lambda: w.assistant.approval)
    w.assistant.allow.emit(w.assistant.approval)
    until(lambda: "Done." in log_text(w) and not w._busy)
    assert (project / "long.vhd").read_text() == LONG + "\n"
    assert (
        w.site.reply == '[data-role="assistant"]'
        and "Here is the file." in log_text(w)
    )
    assert js(w, "document.querySelector('.cm-scroller')?.scrollTop ?? 0") == 0


def test_answer_in_a_panel_without_a_call_is_asked_for_again(make, server):
    w = make("?panel")
    teach(w, server)
    code = (
        "I wrote it for you.\n~~~~\nentity counter is\n  port (clk : in "
        "std_logic);\nend;\n~~~~\n"
    )
    server.replies += [code, "It was only an example."]
    w.send("write a counter")
    until(lambda: "only an example" in log_text(w) and not w._busy)
    assert "side panel" in server.received[-1] and "side panel" in log_text(w)
    server.replies += [code.replace("clk", "clock"), code.replace("clk", "ck")]
    w.send("write it again")
    until(lambda: "keeps writing in a side panel" in log_text(w))
    server.replies.append("Four.")  # the panel is still there, but it is old
    until(lambda: not w._busy)
    w.send("what is two plus two")
    until(lambda: "Four." in log_text(w) and not w._busy)
    assert "side panel" not in server.received[-1]


def halves(text):
    return text[: len(text) // 2] + "~~MORE~~" + text[len(text) // 2 :]


def test_the_rest_of_a_cut_off_answer_is_fetched(make, server, project):
    w = make("?more=same")
    teach(w, server)
    server.replies += [
        "Here it is.\n" + halves(WRITE_LONG),
        "One, two~~MORE~~, three~~MORE~~, four.",
    ]
    w.send("write it")
    until(lambda: w.assistant.approval, 20)
    w.assistant.allow.emit(w.assistant.approval)
    until(lambda: "One, two, three, four." in log_text(w) and not w._busy, 20)
    assert (project / "long.vhd").read_text() == LONG + "\n" and js(
        w, "window.pressed"
    ) == 3
    assert not w.assistant.conversation.cards.get("send")


def test_a_cut_off_answer_that_goes_on_in_a_new_reply(make, server, project):
    w = make("?more=new")
    teach(w, server)
    server.replies += [
        "It counts up.~~MORE~~It never stops.",
        halves(WRITE_LONG),
        "Sorry.",
    ]
    w.send("what does it do")
    until(lambda: "It never stops." in log_text(w) and not w._busy)
    assert "It counts up.\nIt never stops." in log_text(w)
    w.send(
        "write it"
    )  # the halves of a call are never put together, as spaces may be lost
    until(lambda: "Sorry." in log_text(w) and not w._busy)
    assert (
        "smaller parts" in server.received[-1]
        and not (project / "long.vhd").exists()
    )


def _ask_for_partial_reply(w, settings, text):
    w.send(text)
    if settings:
        until(lambda: w.assistant.conversation.cards.get("send"))
        js(w, "document.querySelector('[type=submit]').click()")
    until(
        lambda: (
            "cut off"
            in w.assistant.conversation.cards["send"]
            .findChildren(QLabel)[0]
            .text()
            if w.assistant.conversation.cards.get("send")
            else False
        )
    )


@pytest.mark.parametrize("settings", [{"submit": "manual"}, {}])
def test_the_user_presses_continue_where_the_harness_may_not(
    make, server, settings
):
    w = make(
        "?more=same&label=Continue", **settings
    )  # a bare word could mean anything
    teach(w, server)
    server.replies += ["First part,~~MORE~~ second part."]

    _ask_for_partial_reply(w, settings, "go")
    spin(1)
    assert js(w, "window.pressed ?? 0") == 0 and w.tabs.page() is w.browser.web
    js(
        w,
        "[...document.querySelectorAll('button')].find((b) => b.innerText "
        "=== 'Continue').click()",
    )
    until(lambda: "First part, second part." in log_text(w) and not w._busy)
    assert not w.assistant.conversation.cards.get("send")
    server.replies += ["Half an~~MORE~~ answer."]
    _ask_for_partial_reply(w, settings, "more")
    w.assistant.stop_button.click()
    until(lambda: "Stopped." in log_text(w) and not w._busy)
    w.assistant.read_again.emit()  # as it is
    until(lambda: "Half an" in log_text(w) and not w._busy)


def test_other_buttons_that_say_continue_are_left_alone(make, server):
    w = make("?more=same&label=Continue with Google")
    teach(w, server)
    server.replies += ["The whole answer.~~MORE~~ Never this."]
    w.send("go")
    until(lambda: "The whole answer." in log_text(w) and not w._busy)
    assert js(w, "window.pressed ?? 0") == 0 and "Never this" not in log_text(w)


LOOK = '~~~~\n@@tool read_file\n{"path": "a.vhd"}\n@@end\n~~~~\n'


@pytest.mark.parametrize("kind", ["card", "again"])
def test_another_answer_on_the_page_is_used(make, server, project, kind):
    w = make()
    teach(w, server)
    place = load_site("fake").reply
    server.replies += ["It holds a register.", LOOK, "Now I know."]
    w.send("What is in a.vhd?")
    until(lambda: "a register." in log_text(w) and not w._busy)
    js(w, f"void another('{kind}')")
    until(lambda: "Now I know." in log_text(w) and not w._busy)
    assert "Found another answer on the page. If the page offers" in log_text(w)
    assert server.received[1] == f"({kind})" and "q <= d;" in server.received[2]
    spin(2.5)
    assert (
        len(server.received) == 3 and load_site("fake").reply == place
    )  # used once


def test_another_answer_instead_of_pressing_send(make, server, project):
    w = make(submit="manual")
    teach(w, server)
    press = "document.querySelector('[type=submit]').click()"
    server.replies += ["I'll check the file first.", LOOK, "Now I know."]
    w.send("What is in a.vhd?")
    until(lambda: js(w, "box.value").startswith("You are"))
    until(lambda: w.assistant.conversation.cards.get("send"))
    js(w, press)
    until(lambda: "no tool call" in js(w, "box.value"))
    assert "asked to do it now" in log_text(w)
    js(w, "void another('card')")
    until(lambda: "Result 1" in js(w, "box.value"))
    assert "Found another answer on the page. If the page offers" in log_text(w)
    js(w, "keep()")
    spin(2.5)
    assert "Result 1" in js(w, "box.value") and "press send" in w.status.text()
    js(w, press)
    until(lambda: "Now I know." in log_text(w) and not w._busy)
    assert log_text(w).count("Found another answer") == 1


def test_another_conversation_is_left_alone(make, server, project):
    w = make()
    teach(w, server)
    server.replies += ["It holds a register."]
    w.send("What is in a.vhd?")
    until(lambda: "a register." in log_text(w) and not w._busy)
    js(w, f"void elsewhere({json.dumps(EDIT)})")
    spin(4)
    assert (
        not w._busy and not w.assistant.approval and len(server.received) == 1
    )


SPACED = """Creating it.
~~~~
@@tool write_file
{"path": "b.py"}
@@content
import os

print(1)\n\n
def f():
    a = 1

    return a
@@end
@@tool edit_file
{"path": "b.py"}
@@old
import os

print(1)
@@new
import os
import time

print(2)
@@end
~~~~
"""


@pytest.mark.parametrize(
    "page", ["?lines", "?lines=empty", "?lines=br", "?lines&plain"]
)
def test_blank_lines_in_code_are_kept(make, server, project, page):
    w = make(page)
    if "plain" not in page:
        teach(w, server)
    until(lambda: w.report.get("input") == "found")
    server.replies += [SPACED, "All done."]
    w.send("Make b.py")
    until(lambda: w.assistant.approval)
    w.assistant.always.emit(w.assistant.approval)
    until(lambda: "All done." in log_text(w) and not w._busy)
    end = "\n\ndef f():\n    a = 1\n\n    return a\n"
    assert (
        project / "b.py"
    ).read_text() == "import os\nimport time\n\nprint(2)\n" + end


def test_an_answer_of_only_buttons_is_empty(make, server, project):
    w = make("?actions")
    teach(w, server)
    server.replies += ["", LOOK, "Yes"]
    w.send("What is in a.vhd?")
    until(lambda: "Yes" in log_text(w) and not w._busy)
    assert "It gave an empty answer, so it is asked" in log_text(w)
    assert (
        "2nd Opinion" not in log_text(w)
        and "no tool call" in server.received[1]
    )


def test_message_box_is_found_in_the_panel_around_it(make, server):
    w = make(input="#f", send='[type="submit"]')
    until(lambda: load_site("fake").input == 'textarea[name="msg"]')
    server.replies += ["Fine."]
    w.send("Hello")
    until(lambda: server.received)
    assert "The user's request:\nHello" in server.received[0]


def test_message_box_that_takes_only_real_input(make, server):
    w = make("?trusted")
    until(lambda: w.report.get("input") == "found")
    server.replies += ["Fine."]
    w.send("Hello")
    until(lambda: server.received)
    assert "The user's request:\nHello" in server.received[0]


def test_an_answer_in_a_draft_field_is_read(make, server, project):
    w = make("?draft&actions")
    teach(w, server)
    server.replies += [LOOK, "It is a register."]
    w.send("What is in a.vhd?")
    until(lambda: "It is a register." in log_text(w) and not w._busy)
    assert "Result 1, read_file" in server.received[
        1
    ] and "2nd Opinion" not in log_text(w)
