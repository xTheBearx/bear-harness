"""Several chats work at the same time, each in its own conversation."""

import threading

import pytest
from PySide6.QtWidgets import QLabel

from bear_harness.assistant import TextBlock

from .support import EDIT, js, spin, until

LINE = """~~~~
@@tool edit_file
{"path": "b.txt"}
@@old
%s
@@new
%s
@@end
~~~~
"""


class Script:
    """Gives every chat its own replies, which can wait for a signal."""

    def __init__(self, server):
        self.chats, self.now = {}, threading.local()
        server.received = server.replies = self

    def add(self, *replies, marks):
        """Messages with one of the marks belong to this chat."""
        self.chats[marks] = list(replies)

    def append(self, text):  # the server got a message
        self.now.replies = next(
            replies
            for marks, replies in self.chats.items()
            if any(mark in text for mark in marks)
        )

    def pop(self, _index):  # the server wants the reply to it
        reply = self.now.replies.pop(0)
        if isinstance(reply, threading.Event):
            assert reply.wait(30)
            reply = self.now.replies.pop(0)
        return reply


def words(page):
    return "\n".join(
        b.toPlainText() for b in page.conversation.findChildren(TextBlock)
    )


@pytest.fixture
def two(make, server, project):
    """A window with two chats that know where replies are."""
    (project / "b.txt").write_text("one\ntwo\n")
    w = make(reply='[data-role="assistant"]', reply_timeout=25)
    until(lambda: w.report.get("input") == "found")
    first = w._chat
    w.new_chat()
    until(lambda: w.report.get("input") == "found")
    second = w._chat
    assert second is not first
    return w, first, second


def front(w, page):
    w.tabs.choose(page)
    until(lambda: w._chat is page and w.report.get("input") == "found")


def sign(w, page):
    return w.tabs.tabText(w.tabs.pages().index(page)).partition(" ")[0]


def test_chat_behind_another_asks_in_its_own_place(two, server, project):
    w, first, second = two
    gate, script = threading.Event(), Script(server)
    script.add(gate, EDIT, "Alpha is done.", marks=("alpha", "2, edit_file:"))
    script.add("Beta is done.", marks=("beta",))
    front(w, first)
    w.send("alpha")
    until(lambda: first.conversation.busy)
    assert w._busy and not w.editor.projects.isEnabled()
    _work_in_another_chat(w, first, second)

    gate.set()
    until(lambda: first.conversation.approval)
    # Another chat asks, so the view stays as it is.
    assert w._chat is second and not w.assistant.approval
    assert w.editor.diff is None and w.status.text() == "Ready"
    assert w.waiting.isVisible() and sign(w, first) == "⚠"
    assert w.waiting.text() == "⚠ 1 chat waits for you"
    _answer_from_the_status_bar(w, first)
    assert b'"<b>" & d' in (project / "a.vhd").read_bytes()
    assert "Alpha" not in words(second) and sign(w, first) not in "◐⚠✓✕"


def _work_in_another_chat(w, first, second):
    front(w, second)
    assert not w._busy and w.assistant.send_button.isEnabled()
    assert w.assistant.reset.isEnabled() and w.browser.sites.isEnabled()
    assert not w.settings.isEnabled() and not w.browser.place.isEnabled()
    assert sign(w, first) == "◐"
    index = w.tabs.pages().index(first)
    assert w.tabs.accessibleTabName(index).endswith(", at work")
    w.send("beta")
    until(lambda: "Beta is done." in words(second) and not w._busy)
    assert first.conversation.busy and "Beta" not in words(first)


def _answer_from_the_status_bar(w, first):
    w.waiting.click()
    assert w._chat is first and w.waiting.isHidden()
    assert w.editor.diff and w.tabs.page() is w.editor.diff
    assert w.status.text() == "Waiting for your approval"
    labels = first.conversation.findChildren(QLabel)
    assert any("1 added, 1 removed" in x.text() for x in labels)
    w.assistant.allow_button.click()
    until(lambda: "Alpha is done." in words(first) and not w._busy)
    assert w.settings.isEnabled() and w.editor.projects.isEnabled()
    assert not w.editor.diff


@pytest.mark.parametrize("fails", [False, True])
def test_end_of_a_turn_behind_another_is_shown(two, server, fails):
    w, first, second = two
    gate, script = threading.Event(), Script(server)
    script.add(gate, "" if fails else "Alpha is done.", "", marks=("",))
    front(w, first)
    w.send("alpha")
    until(lambda: first.conversation.busy)
    front(w, second)
    gate.set()
    until(lambda: not first.conversation.busy, 30)
    assert sign(w, first) == ("✕" if fails else "✓")
    assert w.waiting.isVisible() == fails and w.status.text() == "Ready"
    w.tabs.choose(first)
    assert sign(w, first) not in "✓✕" and w.waiting.isHidden()


def test_stop_ends_only_the_chat_in_front(two, server):
    w, first, second = two
    gate, script = threading.Event(), Script(server)
    script.add(gate, "Alpha is done.", marks=("alpha",))
    script.add(gate, "Beta is done.", marks=("beta",))
    for page, word in ((first, "alpha"), (second, "beta")):
        front(w, page)
        w.send(word)
    w.assistant.stop.emit()  # at once, before the turn has really started
    until(lambda: not second.conversation.busy)
    assert "Stopped." in words(second) and first.conversation.busy
    w.close_chat(first)
    assert first in w.browser.pages()  # it is still at work
    gate.set()
    until(lambda: "Alpha is done." in words(first))
    until(lambda: not first.conversation.busy)
    assert "Stopped." not in words(first)
    w.close_chat(first)
    assert w.browser.pages() == [second]


def test_page_at_work_keeps_painting_behind_another(two, server):
    w, first, second = two
    gate, script = threading.Event(), Script(server)
    script.add(gate, "Alpha is done.", marks=("alpha",))
    front(w, first)
    js(
        w,
        "window.n = 0; (function f() { n++; requestAnimationFrame(f) })(); 1",
    )
    w.send("alpha")
    until(lambda: first.conversation.busy)
    front(w, second)
    assert first.isVisible() and second.isVisible()
    assert first in w._covered_panes() and second not in w._covered_panes()

    def frames():
        out = []
        first.site_page.runJavaScript(
            "document.visibilityState + n", 0, out.append
        )
        return until(lambda: out)[0]

    before = frames()
    spin(0.5)
    after = frames()
    assert before.startswith("visible") and after != before
    gate.set()
    until(lambda: not first.conversation.busy)
    assert "Alpha is done." in words(first)
    assert not first.isVisible()  # an idle page costs nothing


def test_allowing_all_edits_counts_for_one_chat(two, server, project):
    w, first, second = two
    script = Script(server)
    alpha = LINE % ("one", "ONE"), LINE % ("ONE", "1"), "Alpha is done."
    script.add(*alpha, marks=("alpha", "b.txt saved"))
    front(w, first)
    w.send("alpha")
    until(lambda: w.assistant.approval)
    w.assistant.always.emit(w.assistant.approval)
    until(lambda: "Alpha is done." in words(first) and not w._busy)
    assert (project / "b.txt").read_text() == "1\ntwo\n"

    script.chats.clear()
    beta = LINE % ("two", "TWO"), "Beta is done."
    script.add(*beta, marks=("beta", "b.txt saved"))
    front(w, second)
    w.send("beta")
    until(lambda: w.assistant.approval)
    assert (project / "b.txt").read_text() == "1\ntwo\n"
    w.assistant.allow_button.click()
    until(lambda: "Beta is done." in words(second) and not w._busy)
    assert (project / "b.txt").read_text() == "1\nTWO\n"


def test_window_closes_while_two_chats_work(two, server):
    w, first, second = two
    gate, script = threading.Event(), Script(server)
    script.add(gate, "Alpha is done.", marks=("alpha",))
    script.add(gate, "Beta is done.", marks=("beta",))
    for page, word in ((first, "alpha"), (second, "beta")):
        front(w, page)
        w.send(word)
    until(lambda: first.conversation.busy and second.conversation.busy)
    w.close()
    assert w.backend.wait_closed(timeout=10)
    gate.set()
