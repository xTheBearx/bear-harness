"""Detect chat selectors and distinguish the latest reply from input."""

import pytest

from bear_harness.sites import load_site

from .support import EDIT, log_text, spin, teach, until


def test_only_the_chosen_tab_is_on_top(make):
    w = make()
    spin(0.3)
    middle = w.editor.mapTo(w, w.editor.rect().center())
    for show, pane in (
        (w.show_code, w.editor),
        (w.show_chat, w.browser),
        (w.show_code, w.editor),
    ):
        show()
        assert pane.isAncestorOf(w.childAt(middle)) or w.childAt(middle) is pane


def test_detects_parts_and_completes_a_turn(make, server, project):
    w = make()
    _learn_selectors(w, server)
    server.replies += [EDIT, "All done."]
    w.editor.open(project / "a.vhd")
    w.show_code()  # replies must keep arriving behind the editor
    w.assistant.ask.setPlainText("Wrap q")
    w.assistant.send_button.click()
    until(lambda: w.assistant.approval)
    assert "Wrap q" in server.received[0] and "@@tool" in server.received[0]
    diff = w.editor.diff
    assert (diff.added, diff.removed) == (1, 1) and diff.names == [
        "1",
        "-",
        "+ 2",
        "3",
    ]
    assert (project / "a.vhd").read_bytes().count(b"<b>") == 0

    w.assistant.allow_button.click()
    until(lambda: "All done." in log_text(w))
    assert (
        project / "a.vhd"
    ).read_bytes() == b'begin\r\n  q <= "<b>" & d;\r\nend;\r\n'
    assert "<b>" in w.editor.current().toPlainText() and w.editor.diff is None
    assert "a.vhd saved" in server.received[1] and "@@tool" not in log_text(w)


def _learn_selectors(w, server):
    until(lambda: w.report.get("input") == "found")
    assert (
        w.assistant.send_button.isEnabled()
    )  # the message box alone is enough
    teach(w, server)
    site = load_site("fake")
    assert (
        site.input == 'textarea[name="msg"]'
        and site.reply == '[data-role="assistant"]'
    )
    assert site.send == 'button[aria-label="Send message"]'


def test_parts_are_learned_one_after_the_other(make, server, project):
    w = make("?plain&late")
    until(lambda: w.report.get("input") == "found")
    assert w.report["send"] == w.report["reply"] == "missing"
    server.replies += [EDIT, "Second.\n~~~~\ncode\n~~~~\nend"]
    w.send("Wrap q")
    until(lambda: w.assistant.approval)
    site = load_site("fake")
    assert site.send == "button.round" and site.reply == "div.from-it"
    w.assistant.allow_button.click()
    until(lambda: "Second." in log_text(w))
    assert b"<b>" in (project / "a.vhd").read_bytes()


def test_a_page_that_formats_messages_and_starts_slowly(make, server, project):
    w = make("?plain&rich&formatted", busy="")
    until(lambda: w.report.get("input") == "found")
    server.replies += [EDIT, "All done."]
    w.send("Wrap q")
    until(lambda: w.assistant.approval, 20)
    assert load_site("fake").reply == "div.from-it"
    assert "Processing" not in log_text(w)  # not taken for the reply
    w.resize(1000, 480)
    until(
        lambda: not w.assistant.allow_button.visibleRegion().isEmpty()
    )  # scrolled into view
    w.assistant.allow_button.click()
    until(lambda: "All done." in log_text(w), 20)
    for page_text in ("Processing", "TEXT", "tokens", "\u29c9"):
        assert page_text not in log_text(w)
    assert b"<b>" in (project / "a.vhd").read_bytes()


def test_code_that_is_out_of_view_is_read(make, server, project):
    w = make("?lazy")
    until(lambda: w.report.get("input") == "found")
    server.replies += [EDIT, "All done."]
    w.send("Wrap q")
    until(lambda: w.assistant.approval)
    w.assistant.allow_button.click()
    until(lambda: "All done." in log_text(w))
    assert "Fake said" not in log_text(w)
    assert b"<b>" in (project / "a.vhd").read_bytes()


@pytest.mark.parametrize("wrong", ["#nothing", "title"])
def test_a_tool_call_shows_where_replies_are(make, server, project, wrong):
    # The saved place for replies is wrong: it matches a heading, or nothing
    # at all.
    w = make("?plain", reply=wrong)
    until(lambda: w.report.get("input") == "found")
    server.replies += [EDIT, "Use @@tool lines, ending in @@end."]
    w.send("Wrap q")
    until(lambda: w.assistant.approval, 15)
    assert load_site("fake").reply == "div.from-it"
    w.assistant.allow_button.click()
    until(lambda: "Use @@tool lines" in log_text(w) and not w._busy)
    assert b"<b>" in (project / "a.vhd").read_bytes()


SAMPLE = """~~~~
@@tool edit_file
{"path": "example.txt"}
@@old
second line
@@new
another line
@@end
~~~~"""


def test_a_copied_sample_is_not_run(make, server, project):
    w = make()
    until(lambda: w.report.get("input") == "found")
    create = (
        '~~~~\n@@tool write_file\n{"path": "pi.py"}\n@@content\nprint(3.14)\n'
        "@@end\n~~~~"
    )
    server.replies += [SAMPLE, create, "Done."]
    w.send("Create pi.py")
    until(
        lambda: w.assistant.approval
    )  # only the second reply asks for anything
    assert "sample from the instructions" in server.received[1]
    w.assistant.allow_button.click()
    until(lambda: "Done." in log_text(w))
    assert (project / "pi.py").read_text() == "print(3.14)\n"


def test_own_message_is_not_taken_for_a_reply(make, server):
    w = make("?plain", reply="div.turn")
    until(lambda: w.report.get("input") == "found")
    server.replies.append("")
    w.send("Wrap q")
    until(lambda: not w._busy)
    assert (
        len(server.received) == 1
    )  # the samples in it were not run and answered


CREATE = (
    '~~~~\n@@tool write_file\n{"path": "pi.py"}\n@@content\nprint(3.14)\n'
    "@@end\n~~~~"
)


@pytest.mark.parametrize("page", ["", "?plain"])
@pytest.mark.parametrize("wrong", ["body", "div.turn", ".from-me"])
def test_a_place_with_own_messages_is_put_right(make, server, page, wrong):
    # The saved place for replies also holds the user's messages, whose
    # samples must not be run.
    w = make(page, reply=wrong, busy="")
    until(lambda: w.report.get("input") == "found")
    server.replies += ["What should it be called?", CREATE, "All done."]
    w.send("Create a file that prints pi")
    until(lambda: "be called?" in log_text(w) and not w._busy, 20)
    if (
        wrong != "div.turn"
    ):  # there the newest one is the reply, once the AI has begun
        assert load_site("fake").reply in (
            '[data-role="assistant"]',
            "div.from-it",
        )
    w.send("pi.py")
    until(lambda: w.assistant.approval)
    assert w.assistant.approval.title == "Create pi.py?"
    w.assistant.allow_button.click()
    until(lambda: "All done." in log_text(w) and not w._busy)
    assert len(server.received) == 3 and "sample from" not in "".join(
        server.received
    )
    assert "coding assistant inside" not in log_text(w)


def test_latest_reply_after_a_restart_is_not_my_message(make, server, project):
    w = make(reply=".from-me")
    until(lambda: w.report.get("input") == "found")
    server.replies.append(CREATE)
    w.send("Create a file that prints pi")
    until(lambda: w.assistant.approval)
    w.backend.stop()
    until(lambda: not w._busy)
    chat = (
        w.backend.chat
    )  # as it is after a restart: it does not know what was sent
    chat._sent, chat._message, chat.site.reply = [], "", ".from-me"
    server.replies.append("All done.")
    w.backend.read_again(w._chat.driver)
    until(lambda: w.assistant.approval)
    assert w.assistant.approval.title == "Create pi.py?"
    assert "coding assistant inside" not in log_text(w)


@pytest.mark.parametrize("page", ["?pauses", "?pauses&plain", "?pauses&stuck"])
def test_a_pause_is_not_the_end_while_the_page_says_so(make, server, page):
    w = make(page, busy="", stable_seconds=0.4)
    until(lambda: w.report.get("input") == "found")
    server.replies += [
        "The first half is here. The second half came later.",
        "A second reply.",
    ]
    w.send("Tell me")
    until(lambda: "first half" in log_text(w) and not w._busy, 20)
    assert "came later." in log_text(w)
    if "stuck" in page:  # the sign was left on, so it is no longer waited for
        w.send("More")
        until(lambda: "A sec" in log_text(w), 7)


def test_picking_my_own_message_is_refused(make, server):
    w = make("?plain", reply=".from-it")
    until(lambda: w.report.get("input") == "found")
    server.replies.append("First.")
    w.send("Say something")
    until(lambda: "First." in log_text(w) and not w._busy)
    picks = iter([("", "clicked"), ("", "div.from-me")])

    async def click(kind):
        return next(picks)

    w.backend.chat._click = click
    w.browser.parts["reply"][2].click()
    until(lambda: "also holds your own message" in log_text(w))
    assert load_site("fake").reply == ".from-it"
