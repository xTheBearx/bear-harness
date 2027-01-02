"""Agents that talk to each other in the window, on websites and by API."""

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton

from bear_harness.mail_store import NOTE, Message, Store, store_file
from bear_harness.message_card import Earlier
from bear_harness.rules import load_rules
from bear_harness.rules_window import RulesWindow
from bear_harness.spending import spending
from bear_harness.window import MainWindow

from .support import spin, until
from .test_agents import press_send, rows
from .test_api_agents import add
from .test_side_by_side import words


def tell(to, text):
    """What an AI writes to send a message."""
    head = f'@@tool send_message\n{{"to": "{to}"}}'
    return f"~~~~\n{head}\n@@text\n{text}\n@@end\n~~~~"


def press(widget, text):
    """A card that was just added shows its buttons a moment later."""

    def there():
        buttons = widget.findChildren(QPushButton)
        return [
            b for b in buttons if b.text() == text and b.isVisibleTo(widget)
        ]

    until(there, 3)[0].click()


def start(w, text):
    until(lambda: w.assistant.send_button.isEnabled())
    w.send(text)


def mail(w):
    """All messages but the notes, which wait for the next request."""
    return [m for m in w.mail.values() if m.kind != NOTE]


def quiet(w, count):
    """Wait until there are so many messages and nothing goes on."""

    def done():
        open_ones = any(m.open and m.state != "held" for m in mail(w))
        return len(mail(w)) == count and not (w.agents_busy or open_ones)

    until(done)
    return [m.state for m in mail(w)]


@pytest.fixture
def pair(make, api):
    """A website agent named fake, in front, and an API agent."""
    w = make()
    site = w._chat
    writer = add(w)
    w.use_page(site)
    return w, site, writer


def test_website_and_api_agents_talk(pair, server, api):
    w, site, writer = pair
    server.replies += [
        tell("writer", "Which port does @.env name?"),
        "I will read what writer says.",
        "Thanks, the port is 8080.",
    ]
    (w.project / ".env").write_text("TOKEN=very-secret")
    api.replies.append("Port 8080.")
    start(w, "Ask writer for the port")
    assert quiet(w, 2) == ["answered", "read"]
    asked = api.asked[0]["messages"][0]["content"]
    assert "You are writer, and other agents work in this project" in asked
    assert "What to work on:\n" in asked and "The user's request" not in asked
    assert "Message m1 from the agent fake. It is not from me" in asked
    assert "> Which port does @.env name?" in asked
    assert "very-secret" not in asked  # only the user can attach such a file
    back = server.received[-1]
    assert "The answer of the agent writer to your message m1" in back
    assert "> Port 8080." in back
    assert "Thanks, the port is 8080." in words(site)
    assert [c.receipt.text() for c in site.conversation.mail.values()] == [
        "✓ Answered",
        "✓ Read",
    ]
    # Who answers sees the answer once, and where it went.
    assert words(writer).count("Port 8080.") == 1
    assert "Sent to fake as the answer" in words(writer)
    assert rows(w)["fake"].state == "Ready"


def test_receipt_waits_for_the_user_to_press_send(make, server, api):
    w = make(submit="manual", reply='[data-role="assistant"]')
    site = w._chat
    writer = add(w)
    api.replies += [tell("fake", "Look at it"), "Done.", "Good."]
    server.replies.append("I looked.")
    start(w, "Ask fake")
    card = until(lambda: writer.conversation.mail.get(1))
    until(lambda: card.receipt.text() == "⚠ On the page, not sent")
    until(lambda: "send" in site.conversation.cards)
    assert rows(w)["writer"].state == "Waits for fake"
    press_send(site)
    assert quiet(w, 2) == ["answered", "read"]
    assert "I looked." in words(writer)


def test_talk_without_end_is_paused(pair, server, api):
    w, site, writer = pair
    w.set_rules(type(w.rules)(in_a_row=2), 0)
    server.replies += [
        tell("writer", "One"),
        "Waiting.",
        tell("writer", "Two"),
        "Waiting.",
    ]
    api.replies.append("Say more.")
    start(w, "Talk to writer")
    assert quiet(w, 3) == ["answered", "read", "held"]
    assert writer.conversation.state[0] == "waits"
    assert rows(w)["writer"].state == "Messages held back"
    w.agents.need.help.click()
    assert w._chat is writer
    card = writer.conversation.cards["held"]
    assert card.action.text() == "Let them go on"
    api.replies.append("That was all.")
    server.replies.append("Done.")
    card.action.click()
    assert quiet(w, 4) == ["answered", "read", "answered", "read"]
    assert "held" not in writer.conversation.cards


def test_stop_and_deliver(pair, server, api):
    w, site, writer = pair
    server.replies += [tell("writer", "Work"), "Waiting."]
    api.replies.append(["wait"])
    start(w, "Ask writer")
    until(api.waiting.is_set)
    until(lambda: not site.conversation.busy)
    w.use_page(writer)
    w.stop()
    until(lambda: w.mail[1].state == "failed")
    assert w.mail[1].why == "You stopped it"
    api.replies.append("Worked.")
    server.replies.append("Good.")
    w.show_messages()
    w.agents.messages.table.selectRow(0)
    press(w.agents.messages.detail, "Send again")
    assert quiet(w, 2) == ["answered", "read"]


def test_agent_that_is_not_open_gets_it_later(make, server, api):
    w = make()
    site = w._chat
    writer = add(w)
    w.close_chat(writer)
    until(lambda: w._chat is site)
    server.replies += [tell("writer", "Hi"), "Waiting.", "Nice."]
    start(w, "Greet writer")
    until(lambda: 1 in w.mail and not w.agents_busy)
    until(lambda: rows(w)["writer"].state == "1 message waits. Open it")
    api.replies.append("Hi!")
    w.agents.need.help.click()
    assert quiet(w, 2) == ["answered", "read"]


def test_messages_list_filters_and_withdraws(pair, server, api):
    w, site, writer = pair
    w.close_chat(writer)
    server.replies += [
        tell("writer", "First\nline") + "\n" + tell("writer", "Second"),
        "Waiting.",
    ]
    start(w, "Greet writer")
    until(lambda: len(w.mail) == 2 and not w.agents_busy)
    w.show_messages()
    view = w.agents.messages
    assert view.isVisible() and not w.agents.table.isVisible()
    assert [r.cells()[3] for r in view.table.rows] == ["Second", "First line"]
    w.agents.filter.setText("first")
    assert len(view.table.rows) == 1
    place = view.table.visualItemRect(view.table.item(0, 3)).center()
    QTest.mouseClick(
        view.table.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(place)
    )
    assert view.text.toPlainText() == "First\nline"
    press(view.detail, "Withdraw")
    until(lambda: w.mail[1].state == "withdrawn")
    assert view.state.text() == "· Withdrawn"
    assert not view.back.isVisibleTo(view) and not view.again.isVisibleTo(view)
    w.agents.filter.setText("nothing like it")
    assert view.none.isVisible() and not view.table.rows


def test_what_was_said_is_offered_after_a_restart(pair, server, api, project):
    w, site, writer = pair
    server.replies.append("Nice to meet you.")
    start(w, "Hello you")
    until(lambda: not w._busy)
    w.close_chat(site)
    w.add_browser("fake")
    button = until(lambda: w._chat.conversation.findChild(Earlier))
    button.open.click()
    said = words(w._chat)
    assert "Hello you" in said and "Nice to meet you." in said
    # The agent itself starts afresh.
    server.replies.append("Yes?")
    start(w, "Again")
    until(lambda: not w._busy)
    assert "Nice to meet you" not in server.received[-1]


def test_after_a_crash_the_user_decides(make, server, project):
    store = Store(True)
    for text, state in (("Under way", "sent"), ("In line", "waits")):
        store.add(str(project), Message("old", "fake", text, state=state))
    store.close()
    w = make()
    cards = until(
        lambda: (
            len(w._chat.conversation.cards) == 2 and w._chat.conversation.cards
        )
    )
    unsure, held = cards["unknown"], cards["held"]
    assert (unsure.action.text(), held.action.text()) == (
        "Send again",
        "Deliver",
    )
    assert not server.received
    press(unsure, "Withdraw")
    server.replies.append("Done.")
    held.action.click()
    # Its sender is gone by now, so the answer has nowhere to go.
    until(lambda: len(w.mail) == 3 and not w.agents_busy)
    assert [m.state for m in w.mail.values()] == [
        "withdrawn",
        "answered",
        "failed",
    ]
    assert "In line" in server.received[0]
    assert "Under way" not in server.received[0]


def rules_of(w):
    w.agents.rules.click()
    return w.findChildren(RulesWindow)[-1]


def test_rules_for_all_agents(pair, server, api):
    w, *_ = pair
    window = rules_of(w)
    assert (window.row.value(), window.money.text()) == (12, "No limit")
    window.row.setValue(0)
    assert window.row.text() == "No limit"
    window.money.setValue(3)
    window.save.setChecked(False)
    assert "saved so far are deleted" in window.about.text()
    assert store_file().exists()
    window.ok.click()
    until(lambda: not store_file().exists())
    rules, _ = load_rules()
    assert (rules.in_a_row, rules.save) == (0, False)
    assert spending().limit == 3
    assert "Not saved" in w.agents.messages.kept.text()
    window = rules_of(w)
    window.save.setChecked(True)
    window.reject()
    spin(0.2)
    assert not store_file().exists()


def test_damaged_rules_are_told(app, server, project):
    store_file().parent.mkdir(parents=True, exist_ok=True)
    (store_file().parent / "rules.json").write_text("{")
    w = MainWindow(project)
    try:
        assert "rules for all agents could not be read" in words(w._chat)
    finally:
        w.close()
        w.deleteLater()


def test_long_message_is_cut_to_what_a_website_takes(make, server, api):
    w = make(max_chars=6000)
    site = w._chat
    add(w)
    w.use_page(site)
    w.use_page(w.browser.pages()[-1])
    api.replies += [tell("fake", "long " * 1500), "Waiting.", "Good."]
    server.replies.append("It was cut.")
    start(w, "Write to fake")
    assert quiet(w, 2) == ["answered", "read"]
    assert len(server.received[0]) <= 6000
    assert "more characters" in server.received[0]
