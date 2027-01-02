"""The Agents view, the setup window and who presses send."""

import threading

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from bear_harness.sites import Site, load_site
from bear_harness.team import (
    AgentProfile,
    load_team,
    save_team,
    team_file,
)

from .support import EDIT, js, spin, until
from .test_browser import separate_browser as separate_browser
from .test_side_by_side import Script, words

SEND = "document.querySelector('[type=submit]').click()"


def rows(w):
    return {r.name: r for r in w.agents.rows}


def press_send(page):
    page.site_page.runJavaScript(SEND)


def found(w):
    return until(lambda: w.report.get("input") == "found")


def start_setup(w, name="reviewer", submit="You", careful=True):
    w.show_agents()
    w.agents.new.click()
    setup = w.setup
    setup.form.name.setText(name)
    setup.form.task.setPlainText("Reviews my changes")
    setup.form.sender.setCurrentText(submit)
    setup.form.careful.setChecked(careful)
    return setup


def go_to_test(setup):
    setup.go.click()
    assert setup.step == 1, setup.problem.text()
    until(lambda: setup.go.isEnabled())
    setup.go.click()
    setup.go.click()
    assert setup.step == 3


def test_agent_is_set_up_and_goes_to_the_background(make, server):
    w = make(submit="manual")
    found(w)
    setup = start_setup(w)
    assert setup.isVisible() and not setup.go.toolTip()
    assert setup.form.sites.currentText() == "fake"
    go_to_test(setup)
    page = setup.page
    assert page.window() is setup and w._chat is page
    assert setup.parts.parts["input"][1].text() == "Found"
    server.replies.append("ready")
    setup.go.click()
    until(lambda: setup.note.isVisible())
    assert "press send" in setup.words.text() and not server.received
    press_send(page)
    until(lambda: setup.ready)
    assert "“ready”" in setup.trial.result.text()
    assert server.received == ["Reply with the word ready."]
    until(lambda: w.setup is None)  # by itself
    assert page.window() is w and page in w.browser.pages()
    assert w._chat is page and w.assistant.website.text() == "reviewer"
    assert rows(w)["reviewer"].state == "Ready"
    assert load_team()[0] == [page.agent] and page.agent.kept
    _gets_its_task_with_the_first_request(w, page, server)


def _gets_its_task_with_the_first_request(w, page, server):
    w.show_agents()
    server.replies.append("It looks right.")
    w.send("Look at a.vhd")
    window = until(lambda: w.page_windows.get(page))
    assert window.passing and w.tabs.page() is w.agents
    press_send(page)
    until(lambda: not w.page_windows)  # its button was pressed
    until(lambda: not w._busy)
    first = server.received[-1]
    assert 'your name is "reviewer". Your task: Reviews my changes' in first
    assert "It looks right." in words(page)


def test_window_can_stay_open_after_the_test(make, server):
    w = make()
    found(w)
    setup = start_setup(w, submit="Bear Harness")
    go_to_test(setup)
    setup.keep.setChecked(True)
    server.replies += ["", "ready"]
    setup.go.click()
    until(lambda: setup.test == "bad", 25)
    assert setup.trial.result.text().startswith("✕")
    assert setup.go.text() == "Send it again"
    setup.go.click()
    until(lambda: setup.ready)
    spin(0.2)
    assert setup.isVisible() and not setup.timer.isActive()
    setup.keep.setChecked(False)
    assert setup.timer.isActive()
    setup.go.click()
    assert w.setup is None


def test_cancel_leaves_nothing_behind(make, server):
    w = make()
    found(w)
    before = w._chat
    setup = start_setup(w, submit="Bear Harness")
    go_to_test(setup)
    page, gate = setup.page, threading.Event()
    Script(server).add(gate, "ready", marks=("",))
    setup.go.click()
    until(lambda: page.conversation.busy)
    QTest.keyClick(setup, Qt.Key.Key_Escape)
    until(lambda: w.setup is None)
    gate.set()
    assert w.browser.pages() == [before] and w._chat is before
    assert load_team()[0] == [] and "reviewer" not in rows(w)
    assert w.browser.lent(page) is False and not w.page_windows


def test_going_back_changes_the_choice(make, server):
    w = make()
    found(w)
    setup = start_setup(w, name="two words")
    setup.go.click()
    assert setup.step == 0 and "without spaces" in setup.problem.text()
    setup.form.name.setText("fake")
    setup.go.click()
    assert "already an agent" in setup.problem.text()
    setup.form.name.setText("first")
    setup.go.click()
    page = setup.page
    setup.back.click()
    setup.form.name.setText("second")
    setup.go.click()
    assert setup.page is page and page.agent.name == "second"
    setup.back.click()
    setup.form.sites.setCurrentText("Another website…")
    setup.go.click()
    assert "Enter the address" in setup.problem.text()
    setup.form.url.setText(server.url + "?other")
    setup.go.click()
    assert setup.step == 1 and page not in w.browser.pages()
    name = setup.page.site_name
    assert name.startswith("127-0-0-1")
    assert load_site(name).submit == "manual"  # as every new website
    assert load_site("fake").submit == "manual"  # chosen in this window
    until(lambda: setup.report.get("input") == "found")
    setup.dismiss()


def test_switch_changes_one_website_at_once(make, server):
    w = make(submit="manual", reply='[data-role="assistant"]')
    found(w)
    w.show_agents()
    about = w.assistant.about
    assert about.sender.currentText() == "You"
    assert w.browser.sender.currentText() == "You"
    about.sender.setCurrentText("Bear Harness")
    assert load_site("fake").submit == "auto"
    assert load_site("duck").submit == "manual"
    assert w.browser.sender.currentText() == "Bear Harness"
    assert rows(w)["fake"].send == "Bear Harness"
    server.replies.append("Done.")
    w.send("Go")
    until(lambda: "Done." in words(w._chat))  # nobody pressed anything
    until(lambda: not w._busy)

    w.browser.sender.setCurrentText("You")
    assert load_site("fake").submit == "manual"
    server.received.clear()
    w.show_chat()
    w.send("Again")
    until(lambda: "send" in w._chat.conversation.cards)
    spin(0.5)
    assert not server.received
    w.stop()
    until(lambda: not w._busy)


@pytest.mark.parametrize("before, after", [("auto", 0), ("manual", 1)])
def test_switch_in_the_setup_window_is_saved(make, server, before, after):
    Site(name="closed", url=server.url, submit=before).save()
    w = make()
    found(w)
    setup = start_setup(w)
    setup.form.sites.setCurrentText("closed")
    assert setup.form.sender.submit == before
    setup.form.sender.setCurrentIndex(after)
    setup.go.click()
    assert load_site("closed").submit == w.site.submit != before
    setup.cancel.click()


def test_late_news_of_a_page_keeps_the_choice(make):
    w = make(submit="manual")
    found(w)
    old = load_site("fake")
    w.set_submit("auto")
    w._site_found(old)  # a copy from before the change
    assert load_site("fake").submit == w.site.submit == "auto"


def test_saved_agent_opens_when_it_is_chosen(make, server):
    save_team([AgentProfile("reader", "fake", "Reads"), AgentProfile("x", "y")])
    w = make()
    found(w)
    w.show_agents()
    assert rows(w)["reader"].kind == "off"
    assert w.agents.cards["off"].figure.text() == "2"
    table = w.agents.table
    table.selectRow([r.name for r in table.rows].index("reader"))
    found(w)
    assert w._chat.agent is w.team[0] and rows(w)["reader"].kind == "idle"
    assert w.tabs.page() is w.agents
    w.choose_agent(w.team[1])  # its website is gone
    assert w._chat.agent is w.team[0]
    w.close_chat(w._chat)
    assert rows(w)["reader"].kind == "off" and len(w.team) == 2
    w.close()
    again = make()
    assert again.tabs.page() is again.agents  # where the user left
    assert set(rows(again)) >= {"reader", "x"}


def test_waiting_agent_is_shown_and_reached(make, server):
    save_team([AgentProfile("reader", "fake", "Reads")])
    w = make(reply='[data-role="assistant"]')
    found(w)
    first = w._chat
    w.show_agents()
    script = Script(server)
    script.add(EDIT, "Done.", marks=("Fix", "2, edit_file:"))
    w.send("Fix it")
    until(lambda: first.conversation.approval)
    w.show_agents()
    w.choose_agent(w.team[0])
    need = w.agents.need
    assert need.isVisible() and need.words.text().startswith("fake: Waiting")
    w.agents.cards["waits"].click()
    assert [r.name for r in w.agents.table.rows] == ["fake"]
    w.agents.filter.setText("nothing like it")
    assert w.agents.none.isVisible() and not w.agents.table.rows
    QTest.keyClick(w.agents.filter, Qt.Key.Key_Escape)
    assert len(w.agents.table.rows) == 2
    need.help.click()
    assert w._chat is first and w.tabs.page() is w.editor.diff
    w.assistant.allow_button.click()
    until(lambda: not w._busy)


def test_page_has_a_window_and_comes_back(make):
    w = make()
    found(w)
    page = w._chat
    w.show_agents()
    w.agents.page.click()
    window = w.page_windows[page]
    assert page.window() is window and window.windowTitle() == "fake: fake"
    w.show_page()
    assert list(w.page_windows.values()) == [window]
    w.show_chat()
    back = w.browser._lent[page].back
    assert back.isVisible() and js(w, "document.title") == "Fake chat"
    back.click()
    assert page.window() is w and page.isVisible() and not w.page_windows
    w.show_page()
    w.new_chat()
    w.close_chat(page)
    assert not w.page_windows and page not in w.browser.pages()


def test_name_and_task_can_be_changed_and_removed(make):
    w = make()
    found(w)
    w.new_chat()
    page, about = w._chat, w.assistant.about
    assert page.agent.name == "fake-2" and not about.remove.isVisibleTo(about)
    w.assistant.sections.setCurrentIndex(1)
    about.name.setText("fake")
    about.save.click()
    assert "already" in about.problem.text() and not page.agent.kept
    about.name.setText("tester")
    about.task.setPlainText("Runs the tests")
    about.save.click()
    assert load_team()[0] == [page.agent] and not about.save.isEnabled()
    assert w.tabs.tabText(w.tabs.pages().index(page)).startswith("tester: ")
    about.remove.click()
    box = w.findChild(QMessageBox)
    assert "tester" in box.text()
    next(b for b in box.buttons() if b.text() == "Remove").click()
    assert load_team()[0] == [] and page not in w.browser.pages()


@pytest.mark.parametrize("minimised", [False, True])
def test_window_closes_during_setup(make, server, minimised):
    w = make()
    found(w)
    setup = start_setup(w, submit="Bear Harness")
    go_to_test(setup)
    gate = threading.Event()
    Script(server).add(gate, "ready", marks=("",))
    setup.go.click()
    until(lambda: setup.page.conversation.busy)
    if minimised:
        w.showMinimized()
    w.close()
    assert w.backend.wait_closed(timeout=10)
    gate.set()
    assert load_team()[0] == []


def test_page_at_work_stays_awake_while_minimised(make, server):
    w = make(reply='[data-role="assistant"]')
    found(w)
    gate = threading.Event()
    Script(server).add(gate, "Done.", marks=("",))
    js(w, "window.n = 0; (function f() { n++; requestAnimationFrame(f) })();1")
    w.send("Go")
    until(lambda: w._busy)
    w.showMinimized()
    spin(0.5)
    before = js(w, "[document.visibilityState, n]")
    spin(0.5)
    after = js(w, "[document.visibilityState, n]")
    assert before[0] == after[0] == "visible" and after[1] > before[1]
    gate.set()
    until(lambda: not w._busy)
    assert "Done." in words(w._chat)


def test_agents_view_works_from_the_keyboard(make):
    save_team([AgentProfile("reader", "fake", "Reads")])
    w = make()
    found(w)
    w.show_agents()
    table = w.agents.table
    assert QApplication.focusWidget() is table
    QTest.keyClick(table, Qt.Key.Key_Down)
    assert w._chat.agent is w.team[0]
    QTest.keyClick(table, Qt.Key.Key_Return)
    assert QApplication.focusWidget() is w.assistant.ask
    table.horizontalHeader().setSortIndicator(0, Qt.SortOrder.DescendingOrder)
    assert [r.name for r in table.rows] == ["reader", "fake"]
    assert table.currentRow() == 0


def test_agent_in_a_separate_browser_window(make, server, separate_browser):
    w = make()
    found(w)
    other = Site(
        name="other",
        url=server.url,
        open_in="edge",
        browser=separate_browser,
        browser_args=["--headless=new", "--no-sandbox"],
        stable_seconds=0.6,
    )
    other.save()
    setup = start_setup(w, submit="You")
    setup.form.sites.setCurrentText("other")
    setup.form.sender.setCurrentText("Bear Harness")
    go_to_test(setup)
    server.replies.append("ready")
    setup.go.click()
    until(lambda: setup.ready)
    setup.go.click()
    page = w._chat
    assert page.agent.name == "reviewer" and page.window() is w
    w.show_page()  # its own window comes up
    assert not w.page_windows and w.tabs.page() is w.agents
    second = start_setup(w, name="second")
    second.form.sites.setCurrentText("other")
    second.go.click()
    assert "has one window" in second.problem.text() and second.step == 0
    second.cancel.click()
    assert w.setup is None and page in w.browser.pages()


def test_agent_with_copy_and_paste_needs_no_check(make):
    Site(name="carried", url="https://ai.example", open_in="copy").save()
    w = make()
    found(w)
    setup = start_setup(w)
    setup.form.sites.setCurrentText("carried")
    assert not setup.form.sender.isEnabled()
    setup.go.click()
    assert setup.ready and "is ready" in setup.trial.words.text()
    setup.go.click()
    assert rows(w)["reviewer"].send == "You, by hand"


def test_damaged_team_file_does_not_stop_the_start(make):
    team_file().parent.mkdir(parents=True, exist_ok=True)
    team_file().write_text("{not json")
    w = make()
    until(lambda: w._chat)
    assert (
        w.team == []
        and team_file().with_name("agents-unreadable.json").exists()
    )
