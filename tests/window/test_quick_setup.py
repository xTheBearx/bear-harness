"""A website agent is trusted once its message box is there, and a part that is
missing later is picked where it was needed."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from bear_harness.chat_delivery import MessageDelivery
from bear_harness.sites import Site, load_site
from bear_harness.team import load_team

from .support import spin, until
from .test_agent_mail import press, tell
from .test_agents import found, rows, start_setup
from .test_api_agents import add
from .test_browser import _click_element
from .test_side_by_side import words


def begin(w, server, query="", **values):
    """Start the setup of an agent on a page like the one in the query."""
    url = server.url + query
    Site(name="other", url=url, min_delay=0, **values).save()
    found(w)
    setup = start_setup(w, submit="Bear Harness", careful=False)
    setup.form.sites.setCurrentText("other")
    setup.form.sender.setCurrentText("Bear Harness")
    setup.go.click()
    assert setup.step == 1, setup.problem.text()
    return setup


@pytest.fixture
def w(make):
    return make()


def test_agent_is_ready_without_a_test(w, server):
    setup = begin(w, server)
    assert setup.signs.signs[2].isHidden() and setup.signs.signs[3].isHidden()
    page = setup.page
    until(lambda: setup.ready)
    assert "reviewer is ready" in setup.site.words.text()
    assert "Press Finish" in setup.site.words.text()
    assert setup.go.text() == "Finish" and setup.cancel.isHidden()
    assert not server.received  # nothing was typed or sent
    assert page in w.browser.pages() and page.agent.kept
    assert load_team()[0] == [page.agent]
    assert rows(w)["reviewer"].state == "Ready"
    server.replies.append("It looks right.")
    w.send("Look at it")  # with the window still there
    until(lambda: w._busy)
    assert setup.go.isEnabled() and not setup.more.isEnabled()
    until(lambda: "It looks right." in words(page) and not w._busy)
    spin(5)
    assert setup.isVisible() and w.setup is setup and page.window() is setup
    assert setup.more.isEnabled()
    setup.go.click()
    assert w.setup is None and page.window() is w
    site = load_site("other")
    assert site.send and site.reply  # found with the first request


def test_check_and_test_are_there_for_who_wants_them(w, server):
    setup = begin(w, server)
    page = setup.page
    until(lambda: setup.ready)
    setup.more.click()
    assert setup.step == 2 and not setup.ready
    assert not setup.signs.signs[3].isHidden() and setup.back.isHidden()
    setup.go.click()
    server.replies.append("ready")
    setup.go.click()
    until(lambda: setup.ready)
    assert server.received == ["Reply with the word ready."]
    setup.more.isHidden()
    setup.reject()
    assert page in w.browser.pages() and page.agent.kept


def test_closing_in_the_check_keeps_an_agent_that_is_ready(w, server):
    setup = begin(w, server)
    page = setup.page
    until(lambda: setup.ready)
    setup.more.click()
    assert setup.cancel.text() == "Close"
    setup.cancel.click()
    assert w.setup is None and page in w.browser.pages()
    assert load_team()[0] == [page.agent]


@pytest.mark.parametrize("how", ["finish", "escape"])
def test_only_the_user_closes_a_window_that_is_done(w, server, how):
    setup = begin(w, server)
    page = setup.page
    until(lambda: setup.ready)
    w.show_agents()
    w.use_page(w.browser.pages()[0])  # look at another agent meanwhile
    w.show_chat()
    spin(5)
    assert setup.isVisible()
    if how == "finish":
        setup.go.click()
    else:
        QTest.keyClick(setup, Qt.Key.Key_Escape)
    assert w.setup is None and page in w.browser.pages() and page.agent.kept


def test_next_agent_can_be_added_from_a_window_that_is_done(w, server):
    first = begin(w, server)
    page = first.page
    until(lambda: first.ready)
    w.new_agent()
    assert w.setup is not first and w.setup.step == 0
    assert page.agent.kept and page.window() is w
    w.new_agent()  # not done, so it only comes to the front
    assert w.setup.step == 0
    w.setup.reject()


def test_pick_for_a_request_leaves_the_setup_window(w, server, monkeypatch):
    quick_look(monkeypatch)
    setup = begin(w, server, send="#gone")
    page = setup.page
    until(lambda: setup.ready)
    server.replies.append("It is done.")
    w.send("Do it")
    until(lambda: not w._busy, 30)
    spin()
    press(page.conversation, "Pick the send button")
    until(lambda: w._picking == "send")
    spin(0.5)
    _click_element(w, "[type=submit]")
    until(lambda: "It is done." in words(page) and not w._busy)
    assert setup.isVisible() and w.setup is setup


def test_signed_out_page_is_told_apart(w, server):
    setup = begin(w, server, "login")
    until(lambda: setup.report)
    until(lambda: "Sign in on the page" in setup.site.words.text())
    setup.patience.timeout.emit()
    assert "Sign in on the page" in setup.site.words.text()
    spin(1.5)
    assert not setup.ready and not setup.go.isEnabled()
    page = setup.page
    page.site_page.runJavaScript(f"location = '{server.url}'")
    until(lambda: setup.ready)  # signed in
    assert not server.received


def test_box_that_is_not_found_leads_to_the_check(w, server):
    """Here the box of the chat is an ordinary field without a name."""
    setup = begin(w, server, "?unusual")
    until(lambda: "Looking for" in setup.site.words.text())
    setup.patience.timeout.emit()
    assert "was not found" in setup.site.words.text()
    setup.site.pick.click()
    until(lambda: w._picking == "input")
    assert "Click the message box" in setup.words.text()
    spin(0.5)
    _click_element(w, "#box")
    until(lambda: setup.step == 2)
    assert not setup.ready and not setup.signs.signs[3].isHidden()
    until(lambda: setup.go.isEnabled())
    setup.go.click()
    assert setup.step == 3
    server.replies.append("ready")
    setup.go.click()
    until(lambda: setup.ready)
    assert setup.page.agent.kept


def test_cancelled_pick_goes_on_waiting(w, server):
    setup = begin(w, server, "?unusual")
    until(lambda: setup.report.get("input") == "missing")
    setup.site.pick.click()
    until(lambda: w._picking == "input")
    setup.site.pick.click()
    until(lambda: not w._picking)
    assert setup.step == 1 and not setup.ready
    page = setup.page
    setup.cancel.click()
    assert page not in w.browser.pages() and not load_team()[0]


def quick_look(monkeypatch):
    """Give up on the send button at once."""

    async def no_button(self, attempt):
        return bool(self.site.send)

    monkeypatch.setattr(MessageDelivery, "_send_ready", no_button)


def test_missing_send_button_is_picked_and_the_request_goes_out(
    make, server, monkeypatch
):
    quick_look(monkeypatch)
    w = make(send="#gone", submit="auto")
    found(w)
    server.replies.append("It is done.")
    w.send("Do it")
    until(lambda: not w._busy, 30)
    assert "send button was not found" in words(w._chat)
    until(lambda: w.assistant.ask.toPlainText() == "Do it")  # not lost
    assert not server.received
    w.show_agents()
    spin()
    press(w._chat.conversation, "Pick the send button")
    until(lambda: w._picking == "send")
    window = w.page_windows[w._chat]  # over any view
    assert "Click the send button" in window.words.text()
    spin(0.5)
    _click_element(w, "[type=submit]")
    until(lambda: "It is done." in words(w._chat) and not w._busy)
    assert len(server.received) == 1 and not w.page_windows
    assert load_site("fake").send != "#gone"
    assert w.assistant.ask.toPlainText() == ""


def test_message_of_an_agent_goes_out_after_the_pick(
    make, server, api, monkeypatch
):
    quick_look(monkeypatch)
    w = make(send="#gone", submit="auto")
    found(w)
    site = w._chat
    add(w)
    api.replies += [tell("fake", "Look at it"), "I wait.", "Thanks."]
    server.replies.append("It is fine.")
    w.send("Ask fake")
    until(lambda: w.mail and w.mail[1].state == "failed", 30)
    until(lambda: not w.agents_busy)
    w.use_page(site)
    spin()
    press(site.conversation, "Pick the send button")
    until(lambda: w._picking == "send")
    spin(0.5)
    _click_element(w, "[type=submit]")
    until(lambda: w.mail[1].state == "answered")
    assert len(server.received) == 1 and "> Look at it" in server.received[0]


def test_missing_reply_is_picked_and_read(make, server):
    w = make(
        reply=".gone", send="[type=submit]", submit="auto", reply_timeout=2
    )
    found(w)
    w.browser.known = None
    server.replies.append("The answer.")
    _blind(w)
    w.send("Do it")
    until(lambda: not w._busy, 30)
    assert "pick it" in words(w._chat).casefold()
    spin()
    press(w._chat.conversation, "Pick the reply text")
    until(lambda: w._picking == "reply")
    spin(0.5)
    _click_element(w, "[data-role=assistant]")
    until(lambda: "your own" in w.page_windows[w._chat].words.text())
    spin(0.5)
    _click_element(w, "[data-role=user]")
    until(lambda: "The answer." in words(w._chat) and not w._busy)
    assert len(server.received) == 1  # asked once only


def _blind(w):
    """The chat cannot find another place for replies by itself."""
    chat = w.backend.runner(w._chat.driver).chat

    async def nothing(*_):
        return False

    chat._find_place = chat._missed = nothing


def test_cancelled_pick_never_sends_later(make, server, monkeypatch):
    quick_look(monkeypatch)
    w = make(send="#gone", submit="auto")
    found(w)
    w.send("Do it")
    until(lambda: not w._busy, 30)
    spin()
    press(w._chat.conversation, "Pick the send button")
    until(lambda: w._picking == "send")
    w.backend.cancel_pick()
    until(lambda: not w._picking)
    w._take_page_back(w._chat)
    w.browser.parts["send"][2].click()  # later, for another reason
    until(lambda: w._picking == "send")
    spin(0.5)
    _click_element(w, "[type=submit]")
    until(lambda: not w._picking)
    spin(0.5)
    assert not server.received and not w._busy
