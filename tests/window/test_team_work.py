"""Hand-overs, questions to several agents, rooms and tasks in the window."""

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QMenu

from bear_harness.ask_window import NEW
from bear_harness.mail_store import ASK, FROM_USER, HANDED
from bear_harness.room_window import RoomWindow
from bear_harness.rooms_view import ALL

from .support import EDIT, asked_of, call, until
from .test_agent_mail import mail, press, start
from .test_api_agents import add
from .test_frames import check
from .test_side_by_side import words


@pytest.fixture
def three(make, api, server):
    """A website agent named fake, in front, and two API agents."""
    w = make()
    site = w._chat
    one, two = add(w, "one"), add(w, "two")
    w.use_page(site)
    return w, site, one, two


def settled(w, count):
    def done():
        open_ones = any(m.open for m in mail(w))
        return len(mail(w)) == count and not (w.agents_busy or open_ones)

    until(done)
    return mail(w)


def hand_window(w, site, server):
    """Open it while the agent is at work, and let that end."""
    w.rename_agent("fake", "Writes the design")
    server.replies += [EDIT, "Half of it is done."]
    start(w, "Invert q")
    until(lambda: site.conversation.approval)
    w.hand_over("fake")
    window = w.handing
    assert "fake is at work" in window.problem.text()
    assert window.text.isReadOnly() and not window.hand.isEnabled()
    w._allow(site.conversation.approval)
    until(lambda: window.ready and window.text.toPlainText())
    return window


def test_the_user_hands_work_over(three, server, api, project):
    w, site, _one, two = three
    (project / "a.vhd").write_text("begin\n  q <= d;\nend;\n")
    window = hand_window(w, site, server)
    text = window.text.toPlainText()
    for line in (
        "Take over the work of the agent fake",
        "It is for this: Writes the design.",
        "> Files that fake changed: a.vhd",
        "> The user: Invert q",
        "> fake: Half of it is done.",
    ):
        assert line in text
    assert window.problem.text() == "" and not window.stop.isVisible()
    window.text.setPlainText("x" * 8001)
    assert "Use at most 8000" in window.problem.text()
    window.text.setPlainText(f"{text}\nAlso invert r.")
    window.to.setCurrentText("two")
    api.replies.append("I go on with it.")
    window.hand.click()
    assert w.handing is None
    (message,) = settled(w, 1)
    assert (message.kind, message.state) == (FROM_USER, "read")
    assert "from me, the user:\nTake over the work" in asked_of(api)
    assert "Also invert r." in asked_of(api)
    assert "I go on with it." in words(two)
    (card,) = two.conversation.mail.values()
    assert card.head.text() == "You to two"


def test_hand_over_in_the_menus(three):
    w, site, *_ = three
    w._agent_menu(site, QPoint(0, 0))
    menu = [m for m in w.findChildren(QMenu) if m.isVisible()][-1]
    entry = next(a for a in menu.actions() if a.text().startswith("Hand over"))
    entry.trigger()
    menu.close()
    assert w.handing.name == "fake"
    first = w.handing
    w.hand_over("one")  # one window at a time
    assert w.handing is not first and w.handing.name == "one"
    w.handing.close()
    assert w.handing is None


def test_an_agent_hands_its_work_over(three, server, api):
    w, site, one, two = three
    server.replies += [
        call("send_message", to="one", text="Write the receiver"),
        "I wait.",
        "Thanks.",
    ]
    api.replies += [
        call("hand_over", to="two", text="This is more for you"),
        "I handed it over.",
        "All of it is written.",
    ]
    start(w, "Ask one")
    asked, handed, answer = settled(w, 3)
    assert (handed.kind, handed.about) == (HANDED, asked.id)
    assert (answer.sender, answer.receiver) == ("two", "fake")
    assert [m.state for m in mail(w)] == ["answered", "answered", "read"]
    assert "> fake to one: Write the receiver" in asked_of(api)
    assert "All of it is written." in server.received[-1]
    assert "Thanks." in words(site)


@pytest.fixture
def asking(three):
    """The window with a question to two agents, not sent yet."""
    w = three[0]
    w.show_agents()
    w.agents.several.click()
    window = w.asking
    assert not window.ask.isEnabled()
    for name in ("fake", "one"):
        window.checks[name].setChecked(True)
    window.text.setPlainText("How should we do it?")
    assert window.note.text() == "2 agents answer"
    return window


def test_question_to_several_changes_nothing(three, asking, server, api):
    w, window = three[0], asking
    write = '@@tool write_file\n{"path": "new.txt"}\n@@content\nx\n@@end'
    server.replies += [f"~~~~\n{write}\n~~~~", "With a FIFO."]
    api.replies.append("With a counter.")
    window.ask.click()
    until(lambda: window.note.text() == "2 of 2 answered")
    until(lambda: not w.agents_busy)
    # Nothing was changed, and the user was not even asked.
    assert not (w.project / "new.txt").exists()
    assert "Only answer the question for now" in server.received[-1]
    assert window.question.text() == "How should we do it?"
    assert [a.shown[1].text for a in window.answers] == [
        "With a counter.",
        "With a FIFO.",
    ]
    assert "This answers your question" in words(three[2])


def test_go_on_with_one_answer(three, asking, server, api):
    w, site, one, _two = three
    window = asking
    server.replies.append("With a FIFO.")
    api.replies.append("With a counter.")
    window.ask.click()
    until(lambda: window.note.text() == "2 of 2 answered")
    until(lambda: not w.agents_busy)
    api.replies.append("I build the counter.")
    window.answers[0].go.click()
    until(lambda: "I build the counter." in words(one))
    until(lambda: window.answers[0].go.isHidden())
    assert "your answer to m1. Carry it out now." in asked_of(api)
    server.replies.append("Fine.")
    start(w, "Anything new?")
    until(lambda: "Fine." in words(site))
    assert "About m2: I go on with the answer of one" in server.received[-1]


def test_earlier_questions_are_kept(three, asking, server, api):
    w, window = three[0], asking
    server.replies.append("So.")
    api.replies.append("So.")
    window.ask.click()
    until(lambda: window.note.text() == "2 of 2 answered")
    until(lambda: not w.agents_busy)
    window.which.setCurrentIndex(0)
    assert window.which.currentText() == NEW
    assert window.ask.isVisible() and not window.ask.isEnabled()
    assert window.names() == ["one", "fake"]
    w.rename_agent("first", "")
    assert list(window.checks) == ["one", "two", "first"]
    assert window.names() == ["one"]
    window.close()
    assert w.asking is None
    w.ask_several()  # the earlier question is still there
    assert w.asking.which.count() == 2 and w.asking.which.currentText() == NEW
    w.asking.close()


def test_agent_that_is_not_open_is_opened(three, server, api):
    w, site, one, _two = three
    w.close_chat(one)
    until(lambda: w._page_of(w._known_agents()["one"]) is None)
    api.replies.append("Here I am.")
    w.ask_agents(["one"], "Are you there?")
    asked, answer = settled(w, 2)
    assert (asked.kind, answer.text) == (ASK, "Here I am.")
    assert w._chat is site  # it opened behind


def test_room_opens_and_closes_by_itself(three):
    w = three[0]
    w.show_rooms()
    rooms = w.agents.rooms
    assert rooms.none.isVisible() and not rooms.room.isVisible()
    w.set_lead("fake", "two")
    w.set_lead("one", "two")
    assert rooms.lead == "two" and rooms.room.isVisible()
    assert rooms.who.text() == "two leads one, fake"
    assert not w.agents.filter.isEnabled()
    w.set_lead("fake", "")
    w.set_lead("one", "")
    assert rooms.none.isVisible() and not rooms.talks


def test_writing_to_a_room(three, server, api):
    w, _site, one, _two = three
    w.set_lead("fake", "two")
    w.set_lead("one", "two")
    w.show_rooms()
    rooms = w.agents.rooms
    rooms.words.setPlainText("We start with the receiver")
    rooms.to.setCurrentText(ALL)
    server.replies.append("Fine.")
    api.replies += ["Good.", "Good."]
    rooms.send.click()
    settled(w, 3)
    (card,) = rooms.talks["two"].mail.values()
    assert card.head.text() == "You to two, one, fake"
    assert card.receipt.text() == "✓ Read"
    # A note of an agent is there too, and starts nothing.
    api.replies += [call("tell_room", text="The port is 8080"), "Told."]
    w.use_page(one)
    start(w, "Tell them the port")
    until(lambda: len(rooms.talks["two"].mail) == 2)
    until(lambda: not w.agents_busy)
    note = list(rooms.talks["two"].mail.values())[-1]
    assert note.head.text() == "one to two, fake"
    assert len(server.received) == 1


def test_tasks_of_a_room(three, server, api):
    w, site, one, two = three
    w.set_lead("fake", "two")
    w.set_lead("one", "two")
    w.show_rooms()
    tasks = w.agents.rooms.list
    assert tasks.none.isVisible() and not tasks.start.isEnabled()
    tasks.new.setText("Write the receiver")
    tasks.add.click()
    until(lambda: tasks.table.rowCount() == 1)
    number = tasks.table.rows[0].key
    server.replies += [
        call("set_task", id=number, state="take"),
        call("set_task", id=number, state="done", result="It works"),
        "All done.",
    ]
    assert tasks.start.isEnabled()
    tasks.start.click()
    until(lambda: tasks.tasks[number].state == "taken", 20)
    until(lambda: tasks.tasks[number].state == "done")
    until(lambda: not w.agents_busy)
    row = [tasks.table.item(0, n).text() for n in range(4)]
    assert row == [
        str(number),
        "Write the receiver  →  It works",
        "✓ Done",
        "fake",
    ]
    assert "two keeps a task list for you" in server.received[0]


def test_the_user_changes_a_task(three):
    w = three[0]
    w.set_lead("one", "two")
    w.show_rooms()
    tasks = w.agents.rooms.list
    w.add_task("two", "Write it")
    until(lambda: tasks.table.rowCount() == 1)
    number = tasks.table.rows[0].key
    assert not tasks.remove.isEnabled()
    tasks.table.selectRow(0)
    press(tasks, "Done")
    until(lambda: tasks.tasks[number].state == "done")
    assert tasks.free.isEnabled() and not tasks.done.isEnabled()
    press(tasks, "Set free")
    until(lambda: tasks.tasks[number].state == "free")
    press(tasks, "Remove")
    until(lambda: tasks.none.isVisible())


def test_task_is_free_again_after_stop(three, server, api):
    w, _site, one, two = three
    w.set_lead("one", "two")
    w.add_task("two", "Write it")
    until(lambda: w.agents.rooms.tasks)
    number = w.agents.rooms.tasks[0].id
    api.replies += [call("set_task", id=number, state="take"), ["wait"]]
    w.start_on_tasks("two")
    until(lambda: w.agents.rooms.tasks[0].agent == "one")
    w.stop_agent("one")
    until(lambda: w.agents.rooms.tasks[0].state == "free")
    until(lambda: not w.agents_busy)


def test_settings_of_a_room(three, api):
    w, _site, one, _two = three
    w.set_lead("one", "two")
    w.show_rooms()
    rooms = w.agents.rooms
    assert not rooms.pinned.isVisible()
    rooms.set.click()
    window = until(lambda: w.findChild(RoomWindow))
    check(window)
    assert window.note.hasFocus() and window.tells.isChecked()
    window.note.setPlainText("x" * 1001)
    assert not window.ok.isEnabled() and "at most" in window.problem.text()
    window.note.setPlainText("Link the issue\nin each commit")
    window.tells.setChecked(False)
    window.ok.click()
    until(lambda: rooms.pinned.isVisible())
    assert rooms.pinned.text() == "Pinned: Link the issue in each commit"
    assert not rooms.rooms["two"].tells
    api.replies.append("Fine.")
    w.use_page(one)
    start(w, "Hello")
    until(lambda: "Fine." in words(one))
    assert "Link the issue\nin each commit" in asked_of(api)


def test_same_files_show_in_the_room(three, server, api):
    w, _site, _one, _two = three
    w.set_lead("fake", "two")
    w.set_lead("one", "two")
    w.show_rooms()
    tasks = w.agents.rooms.list
    for text in ("Write it", "Test it"):
        w.add_task("two", text)
    until(lambda: tasks.table.rowCount() == 2)
    first, second = (line.key for line in tasks.table.rows)
    server.replies += [
        call("set_task", id=first, state="take", files="src"),
        ["wait"],
    ]
    api.replies += [
        call("set_task", id=second, state="take", files="src/a.vhd"),
        ["wait"],
    ]
    w.start_on_tasks("two")
    until(lambda: all(line.clashes for line in tasks.table.rows))
    cells = [tasks.table.item(0, n).text() for n in (1, 2)]
    assert cells == [
        f"Write it  ·  src  ⚠ Same files as task {second}",
        "⚠ At work",
    ]
    for name in ("fake", "one"):
        w.stop_agent(name)
    until(lambda: not w.agents_busy)
    until(lambda: not any(line.clashes for line in tasks.table.rows))
