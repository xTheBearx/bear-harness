"""The settings of an agent, from a right-click and by keyboard."""

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from bear_harness.agent_place import PlaceFacts
from bear_harness.sites import Site, load_site
from bear_harness.team import load_team

from .support import spin, until
from .test_agent_mail import press, start
from .test_api_agents import add, ask, check
from .test_reminded import one
from .test_side_by_side import words

MOUSE = QContextMenuEvent.Reason.Mouse
KEYS = QContextMenuEvent.Reason.Keyboard


@pytest.fixture
def w(make, api, server):
    """builder on a website, in front, and the API agent writer. Another
    website is known as well."""
    w = make()
    site = w._chat
    w.rename_agent("builder", "Builds")
    add(w, "writer")
    w.use_page(site)
    w.show_agents()
    Site(
        name="other",
        url=server.url + "?plain",
        submit="manual",
        min_delay=0,
        stable_seconds=0.6,
        busy="#stop",
        reply_timeout=8,
    ).save()
    return w


def menu_at(w, widget, place, reason=MOUSE):
    for old in w.findChildren(QMenu):
        old.close()
    event = QContextMenuEvent(reason, place, widget.mapToGlobal(place))
    QApplication.sendEvent(widget, event)
    return until(
        lambda: [
            m
            for m in w.findChildren(QMenu)
            if m.isVisible() and "Settings…" in [a.text() for a in m.actions()]
        ]
    )[-1]


def choose(menu, text):
    next(a for a in menu.actions() if a.text() == text).trigger()
    menu.close()


def settings(w, name):
    w.show_settings(w._known_agents()[name])
    return w.settings_windows[-1]


def test_right_click_wherever_agents_are_listed(w):
    table = w.agents.table
    line = [r.name for r in table.rows].index("writer")
    spot = table.visualItemRect(table.item(line, 2)).center()
    QTest.mouseClick(table.viewport(), Qt.MouseButton.RightButton, pos=spot)
    choose(menu_at(w, table.viewport(), spot), "Settings…")
    (window,) = w.settings_windows
    assert window.windowTitle() == "Settings of writer"
    assert w._chat.agent.name == "builder"  # nobody else was opened
    window.reject()

    w.arrange_agents()
    tree = w.arranging.tree
    item = tree.topLevelItem(0).child(1)
    spot = tree.visualItemRect(item).center()
    choose(menu_at(w, tree.viewport(), spot), "Settings…")
    assert w.settings_windows[0].agent.name == tree.name(item)
    w.settings_windows[0].reject()
    w.arranging.accept()

    w.show_chat()
    index = w.tabs.pages().index(w._chat)
    spot = w.tabs.tabRect(index).center()
    choose(menu_at(w, w.tabs, spot), "Settings…")
    assert w.settings_windows[0].agent is w._chat.agent


def test_by_keyboard(w):
    w.show_chat()
    choose(menu_at(w, w.tabs, QPoint(0, 0), KEYS), "Settings…")
    assert w.settings_windows[0].agent is w._chat.agent
    w.settings_windows[0].reject()
    assert not w.settings_windows
    w.commands.commands["agent-settings"].trigger()
    assert w.settings_windows[0].agent is w._chat.agent


def test_same_window_and_its_changes_show_everywhere(w):
    window = settings(w, "builder")
    assert settings(w, "builder") is window and len(w.settings_windows) == 1
    about = window.about
    about.name.setText("writer")
    about.save.click()
    assert "already an agent" in about.problem.text()
    about.name.setText("maker")
    about.task.setPlainText("Makes it")
    about.save.click()
    assert window.windowTitle() == "Settings of maker"
    assert not about.save.isEnabled() and about.problem.isHidden()
    assert one(w, "maker").task == "Makes it"
    assert w.assistant.about.name.text() == "maker"
    about.sender.setCurrentText("You")
    assert load_site("fake").submit == "manual"


def test_one_that_is_not_open(w, server):
    """All of it can be changed without opening a page."""
    writer = one(w, "writer").key
    w.close_chat(writer)
    w.close_chat(w._chat)
    page, pages = w._chat, len(w.browser.pages())
    about = settings(w, "writer").about
    about.name.setText("author")
    spin()
    assert not about.verticalScrollBar().maximum()  # all of it shows
    about.save.click()
    assert "author" in [a.name for a in load_team()[0]]
    assert not about.page.isVisibleTo(about)
    stands = about.findChild(PlaceFacts)
    assert stands.lead.list.currentText() == "You"
    press(about, "Change model or key…")
    form = w.api_setup
    check(form)
    form.model.list.setCurrentIndex(1)
    model = form.model.name()
    form.add.click()
    until(lambda: w.api_setup is None)
    saved = {a.name: a for a in load_team()[0]}
    assert saved["author"].api.model == model == about.api.model.text()
    assert (w._chat, len(w.browser.pages())) == (page, pages)


def test_moved_to_another_website(w, server):
    page = w._chat
    server.replies.append("Hello.")
    ask(w, "Hello")
    about = settings(w, "builder").about
    about.site.setCurrentText("other")
    assert "new chat on other" in about.moves.text() and about.agent.site == (
        "fake"
    )
    about.save.click()
    until(lambda: w._chat is not page)
    assert w._chat.site_name == "other" and w._chat.agent.name == "builder"
    assert one(w, "builder").forgot  # so it will be reminded
    saved = {a.name: a for a in load_team()[0]}
    assert saved["builder"].site == "other"
    assert about.moves.isHidden()


def test_closed_one_is_moved_without_a_page(w):
    builder = w._chat.agent
    w.use_page(one(w, "writer").key)
    w.close_chat(next(p for p in w.browser.pages() if p.agent is builder))
    about = settings(w, "builder").about
    about.site.setCurrentText("other")
    about.save.click()
    assert {a.name: a for a in load_team()[0]}["builder"].site == "other"
    assert one(w, "builder").site == "other"


def test_not_moved_while_it_works(w, server):
    server.delay = 3
    server.replies.append("Done.")
    start(w, "Do it")
    about = settings(w, "builder").about
    about.site.setCurrentText("other")
    about.save.click()
    assert "at work" in about.problem.text()
    assert w._chat.site_name == "fake" and w._chat.agent.site == "fake"
    until(lambda: not w._busy)
    assert "Done." in words(w._chat)


def test_removed_agent_takes_its_window_along(w):
    settings(w, "writer")
    w._forget_agent(w._known_agents()["writer"])
    spin()
    assert not w.settings_windows
