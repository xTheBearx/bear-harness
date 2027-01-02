"""Requests that go out at times the user set, in the window."""

import time

import pytest
from PySide6.QtCore import QDateTime, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from bear_harness.mail_store import TIMED
from bear_harness.schedule_store import Schedule, load_schedules
from bear_harness.schedule_times import Timing
from bear_harness.schedule_window import ScheduleWindow
from bear_harness.spending import set_limit, spend
from bear_harness.window import MainWindow

from .support import allow, edit, spin, until
from .test_agents import press_send
from .test_api_agents import add
from .test_side_by_side import words

HOURLY = Timing("every", minutes=60)


def plan(w, name, text="Look at the log", timing=HOURLY):
    one = Schedule(w.schedules.new_id(), str(w.project), name, text, timing)
    w.schedules.put(one)
    return one


def strike(w, one):
    """Its time has come."""
    one.next = time.time() - 1
    w.schedules.look()


def sent(w):
    return [m for m in w.mail.values() if m.kind == TIMED]


def cell(w, title, line=0):
    return w.agents.schedules.table.cell(line, title).text()


def form_of(w) -> ScheduleWindow:
    return until(lambda: w.findChildren(ScheduleWindow))[-1]


def test_an_agent_that_is_closed_is_opened_behind(make, api, project):
    w = make()
    add(w)
    one = plan(w, "writer", "Write the news")
    w.close()
    w = MainWindow(project)
    w.show()
    try:
        front = w._chat
        assert not w._page_of(w.team[0])
        one = w.schedules.get(one.id)
        api.replies.append("Nothing is new.")
        strike(w, one)
        until(lambda: sent(w) and sent(w)[0].state == "read")
        page = w._page_of(w.team[0])
        assert w._chat is front is not page
        assert "Nothing is new." in words(page)
        asked = api.asked[-1]["messages"][0]["content"]
        assert "Write the news" in asked and "may be away now" in asked
        assert "Edits and commands still need an approval" in asked
        w.show_schedules()
        assert cell(w, "Last").endswith("✓ Done")
        assert cell(w, "When") == "Every hour"
    finally:
        w.close()


def test_a_schedule_gives_no_right(make, api, project):
    w = make()
    writer = add(w)
    one = plan(w, "writer", "Invert q")
    before = (project / "a.vhd").read_text()
    api.replies += [edit(), "Done."]
    strike(w, one)
    until(lambda: writer.conversation.approval)
    assert (project / "a.vhd").read_text() == before
    # Nothing more is asked of it while that waits.
    strike(w, one)
    assert one.note.startswith("Skipped") and len(sent(w)) == 1
    assert w.schedules.hindrance(one)
    allow(w, writer)
    until(lambda: sent(w)[0].state == "read")
    assert (project / "a.vhd").read_text() != before


def test_on_a_website_the_user_still_presses_send(make, server):
    w = make(submit="manual", reply='[data-role="assistant"]')
    page = w._chat
    w.keep_agent(page)
    one = plan(w, page.agent.name)
    w.show_schedules()
    server.replies.append("The log is fine.")
    strike(w, one)
    until(lambda: cell(w, "Last").endswith("⚠ Press send"))
    spin(0.5)
    assert server.received == []
    strike(w, one)
    assert one.note.startswith("Skipped")
    until(lambda: "send" in page.conversation.cards)
    press_send(page)
    until(lambda: sent(w)[0].state == "read")
    assert "The log is fine." in words(page)


def test_it_waits_for_an_agent_at_work(make, api):
    w = make()
    writer = add(w)
    one = plan(w, "writer")
    api.replies += [edit(), "First.", "Second."]
    until(lambda: w.assistant.send_button.isEnabled())
    w.send("Invert q")
    until(lambda: writer.conversation.approval)
    strike(w, one)
    until(lambda: sent(w))
    w.show_schedules()
    assert cell(w, "Last").endswith("· Waits for its turn")
    allow(w, writer)
    until(lambda: sent(w)[0].state == "read")
    assert words(writer).index("First.") < words(writer).index("Second.")


def test_the_limit_on_money_holds(make, api):
    w = make()
    add(w)
    assert "no limit is set" in w.about_sending("writer")
    spend("another", 1.0, True)
    set_limit(0.5)
    assert w.about_sending("writer") == ""
    one = plan(w, "writer")
    for count in range(1, 4):
        strike(w, one)
        until(lambda n=count: [m.state for m in sent(w)] == ["failed"] * n)
        until(lambda: not w.agents_busy)
    assert not api.asked
    w.show_schedules()
    w.agents.schedules.table.selectRow(0)
    until(lambda: cell(w, "Last") == "⚠ Paused")
    assert "limit for today is reached" in w.agents.schedules.why.text()
    assert cell(w, "Next") == "Paused" and not one.on


def test_a_stopped_agent_stays_stopped(make, api):
    w = make()
    writer = add(w)
    one = plan(w, "writer")
    api.replies += [edit(), "Done."]
    until(lambda: w.assistant.send_button.isEnabled())
    w.send("Invert q")
    until(lambda: writer.conversation.approval)
    w.stop_agent("writer")
    until(lambda: not w.agents_busy)
    strike(w, one)
    until(lambda: sent(w) and sent(w)[0].state == "held")
    assert len(api.asked) == 1


def test_it_ends_no_pause_of_two_agents(make, api):
    w = make()
    add(w)
    one = plan(w, "writer")
    pair = frozenset(("writer", "fake"))
    w.backend.post._in_a_row[pair] = 12
    api.replies.append("Fine.")
    strike(w, one)
    until(lambda: sent(w) and sent(w)[0].state == "read")
    assert w.backend.post._in_a_row[pair] == 12


def test_made_and_changed_by_keyboard(make, api):
    w = make()
    add(w)
    w.activateWindow()
    w.menuBar().refresh()  # as an opening menu does
    w.menuBar().commands["agent-schedule"].trigger()
    form = form_of(w)
    form.activateWindow()
    spin()
    assert form.agent.currentText() == "writer"
    assert form.text.hasFocus() and not form.save.isEnabled()
    assert form.save.toolTip() == "Write what the agent should do."
    QTest.keyClicks(form.text, "Read the log")
    QTest.keyClick(form.text, Qt.Key.Key_Tab)
    spin()
    QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Right)
    assert form.when.kind.currentText() == "On days"
    for tick in form.when.ticks[5:]:
        tick.click()
    assert form.next.text().startswith("Mon to Fri at 09:00, next ")
    form.save.click()
    until(lambda: not w.findChildren(ScheduleWindow))
    assert w.agents.lists.currentWidget() is w.agents.schedules
    one = load_schedules()[0][0]
    assert (one.agent, one.text) == ("writer", "Read the log")
    assert one.timing == Timing("days", "09:00", (0, 1, 2, 3, 4))


def test_changed_in_its_window(make, api):
    w = make()
    add(w)
    plan(w, "writer", "Read the log", Timing("days", "09:00", range(5)))
    w.show_schedules()
    pane = w.agents.schedules
    pane.table.selectRow(0)
    pane.change.click()
    form = form_of(w)
    assert form.text.toPlainText() == "Read the log"
    assert [t.isChecked() for t in form.when.ticks] == [True] * 5 + [False] * 2
    form.when.kind.setCurrentText("At intervals")
    form.when.step.setValue(30)
    form.save.click()
    until(lambda: cell(w, "When") == "Every 30 minutes")


@pytest.mark.parametrize(
    "timing",
    [
        Timing("once", "2099-01-04T17:30"),
        Timing("once", "2026-01-04T17:30"),  # it is over
        Timing("days", "07:15", (1, 3)),
        Timing("every", minutes=45),
    ],
)
def test_each_kind_shows_what_was_set(make, api, timing):
    w = make()
    add(w)
    one = plan(w, "writer", timing=timing)
    w.change_schedule(one.id)
    form = form_of(w)
    assert form.when.timing() == timing
    assert form.save.isEnabled() is ("2026" not in timing.at)
    form.reject()


def test_a_click_marks_what_typing_replaces(make, api):
    w = make()
    add(w)
    w.new_schedule("writer")
    form = form_of(w)
    form.activateWindow()
    form.when.kind.setCurrentText("On days")
    spin()
    words = form.when.daily.lineEdit()
    QTest.mouseClick(words, Qt.MouseButton.LeftButton, pos=QPoint(8, 8))
    until(lambda: words.selectedText() == "09")
    QTest.keyClicks(form.when.daily, "1745")
    assert form.when.timing().at == "17:45"
    form.reject()


def test_what_is_missing_is_told(make, api):
    w = make()
    add(w)
    w.new_schedule("writer")
    form = form_of(w)
    form.text.setPlainText("Read the log")
    past = QDateTime.currentDateTime().addSecs(-3600)
    form.when.kind.setCurrentText("Once")
    form.when.date.setMinimumDate(past.date())
    form.when.date.setDate(past.date())
    form.when.at.setTime(past.time())
    assert form.next.text() == "✕ Choose a time that is still to come."
    assert not form.save.isEnabled()
    form.when.kind.setCurrentText("On days")
    for tick in form.when.ticks:
        tick.click()
    assert form.save.toolTip() == "Choose at least one day."
    form.when.kind.setCurrentText("At intervals")
    assert form.save.isEnabled()
    form.reject()


def test_the_buttons_of_the_list(make, api):
    w = make()
    add(w)
    w.show_schedules()
    pane = w.agents.schedules
    assert pane.none.isVisible() and not pane.pause.isEnabled()
    assert pane.pause.toolTip() == "Choose a schedule first."
    plan(w, "writer")
    pane.table.selectRow(0)
    api.replies.append("Fine.")
    pane.now.click()
    until(lambda: sent(w) and sent(w)[0].state == "read")
    until(pane.now.isEnabled)
    pane.pause.click()
    assert cell(w, "Next") == "Paused" and pane.pause.text() == "Go on"
    w.agents.filter.setText("nothing like it")
    assert pane.table.rowCount() == 0
    w.agents.filter.clear()
    pane.table.selectRow(0)
    pane.remove.click()
    assert pane.table.rowCount() == 0 and load_schedules()[0] == []


def test_it_follows_its_agent(make, api):
    w = make()
    writer = add(w)
    one = plan(w, "writer")
    w.rename_agent("editor", "")
    assert one.agent == "editor"
    w._agent_menu(writer, w.mapToGlobal(w.rect().center()))
    menu = until(lambda: [m for m in w.findChildren(QMenu) if m.isVisible()])
    offered = [a.text() for a in menu[-1].actions()]
    menu[-1].close()
    assert "New schedule…" in offered
    w._forget_agent(writer.agent)
    assert not one.on and "editor was removed" in one.why


@pytest.mark.parametrize("submit", ["manual", "auto"])
def test_what_to_know_about_a_website(make, submit):
    w = make(submit=submit)
    w.keep_agent(w._chat)
    told = w.about_sending("fake")
    assert ("until you press send" in told) is (submit == "manual")
    assert "terms restrict automated use" in told
