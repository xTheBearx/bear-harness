"""API agents in the window: set up, at work, at the limit and removed."""

import socket

import keyring
import pytest
from keyring.backends import fail
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton

from bear_harness.dialogs import Settings
from bear_harness.record import log
from bear_harness.sites import home
from bear_harness.spending import set_limit, spend
from bear_harness.team import load_team

from .support import EDIT, until
from .test_agents import rows
from .test_side_by_side import words

LOCAL = 2  # the place of this computer in the list of providers


def open_form(w):
    w.show_agents()
    w.agents.new_api.click()
    return w.api_setup


def check(form, state="ok"):
    form.check.click()
    until(lambda: form.state == state)


def add(w, name="writer", key="secret", local=""):
    form = open_form(w)
    if local:
        form.provider.setCurrentIndex(LOCAL)
        form.url.setText(local)
    form.name.setText(name)
    form.key.secret.setText(key)
    check(form)
    form.add.click()
    until(lambda: w.api_setup is None)
    return w._chat


def ask(w, text):
    until(lambda: w.assistant.send_button.isEnabled())
    w.send(text)
    until(lambda: not w._busy)


def _fill_in(w, form, key_store):
    assert not form.add.isEnabled()
    form.name.setText("writer")
    form.task.setPlainText("Writes the documentation")
    check(form, "bad")
    assert "No key is saved" in form.problem.text()
    form.key.secret.setText("wrong")
    check(form, "bad")
    assert "refused the key" in form.problem.text() and not key_store.keys
    form.key.secret.setText("top-secret-1")
    check(form)
    assert "Nothing was charged" in form.problem.text()
    assert form.model.prices.isHidden()
    form.model.list.setCurrentIndex(2)
    assert not form.model.prices.isHidden()  # its price is not listed
    form.model.list.setCurrentIndex(0)
    form.add.click()
    until(lambda: w.api_setup is None)
    assert list(key_store.keys.values()) == ["top-secret-1"]


def test_agent_with_a_key_edits_a_file(make, api, key_store, project):
    w = make()
    _fill_in(w, open_form(w), key_store)
    page = w._chat
    api.replies += [EDIT, "Done."]
    until(lambda: w.assistant.send_button.isEnabled())
    w.send("Fix the register")
    w._allow(until(lambda: page.conversation.approval))
    until(lambda: not w._busy)
    assert b'"<b>" & d' in (project / "a.vhd").read_bytes()
    assert "Done." in words(page)
    first = api.asked[0]["messages"][0]["content"]
    assert 'your name is "writer". Your task: Writes the doc' in first
    row = rows(w)["writer"]
    assert (row.cost, row.send) == ("$0.02", "Bear Harness")
    assert w.assistant.about.api.cost.text() == "$0.02"
    _keeps_the_key_out_of_files(w)


def _keeps_the_key_out_of_files(w):
    assert load_team()[0] == [w._chat.agent]
    files = [p for p in home().rglob("*") if p.is_file()]
    assert files and not any(b"top-secret" in p.read_bytes() for p in files)
    assert "top-secret" not in log.text(private=True)


def test_without_a_key_store(make, api, monkeypatch):
    keyring.set_keyring(fail.Keyring())
    w = make()
    form = open_form(w)
    until(lambda: "no key store" in form.key.note.text())
    form.name.setText("writer")
    form.key.place._group.button(1).click()
    form.key.named.setText("not a name")
    form.check.click()
    assert "name of the variable" in form.problem.text()
    form.key.named.setText("HARNESS_TEST_KEY")
    check(form, "bad")
    assert "HARNESS_TEST_KEY is not set" in form.problem.text()
    monkeypatch.setenv("HARNESS_TEST_KEY", "from-variable")
    check(form)
    form.add.click()
    until(lambda: w.api_setup is None)
    assert w.assistant.about.api.key.text() == "In HARNESS_TEST_KEY"
    add(w, "other")
    until(lambda: "forgotten when Bear Harness closes" in words(w._chat))
    api.replies.append("Hello.")
    ask(w, "Hi")
    assert api.keys[-1] == "secret" and "Hello." in words(w._chat)


def test_models_on_this_computer_are_free(make, api):
    w = make()
    one = add(w, "one", local=api.url)
    two = add(w, "two", local=api.url)
    assert one is not two and {one, two} < set(w.browser.pages())
    api.replies += ["First.", "Second.", "Third."]
    ask(w, "Hi")
    ask(w, "And")
    assert len(api.asked[-1]["messages"]) == 3
    w.new_chat()
    until(lambda: not w._busy)
    ask(w, "New")
    assert len(api.asked[-1]["messages"]) == 1
    assert w._chat is two and "Second." not in words(two)
    assert rows(w)["two"].cost == "free" and set(api.keys) == {""}


def test_limit_gives_the_request_back(make, api):
    w = make()
    page = add(w)
    limit = w.assistant.about.api.limit
    assert limit.text() == "No limit"
    spend("another", 1.0, True)
    limit.setValue(0.5)
    until(lambda: w.assistant.send_button.isEnabled())
    w.send("Write the manual")
    until(lambda: "limit for today is reached" in words(page))
    until(lambda: w.assistant.ask.toPlainText() == "Write the manual")
    assert not api.asked
    w.assistant.sections.setCurrentIndex(1)
    limit.setValue(5)
    api.replies.append("Here it is.")
    ask(w, "Write the manual")
    assert "Here it is." in words(page)
    assert w.assistant.about.api.total.text() == "$1.01"


def test_limit_in_the_middle_of_the_work(make, api):
    w = make()
    page = add(w)
    set_limit(0.008)  # enough for one request
    api.replies += ['~~~~\n@@tool list_files\n{"path": "."}\n@@end\n~~~~']
    ask(w, "Look around")
    assert "limit for today is reached" in words(page)
    assert w.assistant.ask.toPlainText() == ""  # it was sent, and worked on
    set_limit(2)
    api.replies.append("I see one file.")
    again = [b for b in page.conversation.findChildren(QPushButton)]
    next(b for b in again if b.text() == "Go on").click()
    until(lambda: "I see one file." in words(page))
    assert "a.vhd" in api.asked[-1]["messages"][-1]["content"]


def test_website_and_api_agent_work_side_by_side(make, api, server):
    w = make()
    until(lambda: w.report.get("input") == "found")
    web = w._chat
    server.delay, server.replies = 1, ["From the website."]
    w.send("Hi website")
    page = add(w)
    api.replies.append(["wait"])
    until(lambda: w.assistant.send_button.isEnabled())
    w.send("Hi API")
    until(api.waiting.is_set)
    assert page.conversation.busy and rows(w)["writer"].kind == "busy"
    until(lambda: "From the website." in words(web))
    w.stop()
    until(lambda: not page.conversation.busy)
    assert "Stopped." in words(page)
    assert rows(w)["writer"].cost.startswith(("about", "under"))


def test_model_can_be_changed_and_the_agent_removed(make, api):
    w = make()
    page = add(w)
    w.change_api()
    form = w.api_setup
    assert not form.name.isVisible() and form.windowTitle() == "Change writer"
    check(form)
    form.model.list.setCurrentIndex(1)
    form.add.click()
    until(lambda: w.api_setup is None)
    assert w._chat is not page and w._chat.agent.name == "writer"
    api.replies.append("Hello.")
    ask(w, "Hi")
    assert api.asked[-1]["model"] == "claude-haiku-4-5"
    assert api.asked[-1]["max_tokens"] == 8_000
    saved = load_team()[0][0]
    assert saved.api.model == "claude-haiku-4-5"
    w.assistant.about.name.setText("author")
    w.assistant.about.save.click()
    assert rows(w)["author"].cost != "$0.00"
    w._forget_agent(w._chat.agent)
    assert not load_team()[0] and "author" not in rows(w)


@pytest.mark.parametrize("last", [False, True])
def test_saved_agent_opens_again(make, api, last):
    w = make()
    page = add(w)
    agent = page.agent
    if last:
        for other in [p for p in w.browser.pages() if p is not page]:
            w.close_chat(other)
        w.close_chat(page)
        assert w._chat is not page  # there is always one chat
    else:
        w.close_chat(page)
        assert rows(w)["writer"].kind == "off"
        w.choose_agent(agent)
    api.replies.append("Back again.")
    assert w._chat.agent is agent
    ask(w, "Hi")
    assert "Back again." in words(w._chat)


def test_settings_open_for_an_api_agent(make, api):
    w = make()
    add(w)
    w.open_settings()
    dialog = w.findChild(Settings)
    until(lambda: dialog.ok.isEnabled())
    done = []
    dialog.applied.connect(
        lambda: done.append((dialog.tools_changed, dialog.site_changed))
    )
    dialog.standard.setCurrentIndex(1)
    dialog.ok.click()
    assert until(lambda: done) == [(True, False)]


def test_a_check_can_be_stopped(make, api):
    w = make()
    form = open_form(w)
    form.provider.setCurrentIndex(LOCAL)
    assert "Ollama" in form.about.text() and not form.key.isVisible()
    with socket.create_server(("127.0.0.1", 0)) as silent:
        form.url.setText(f"http://127.0.0.1:{silent.getsockname()[1]}/v1")
        form.check.click()
        assert "Checking…" in form.check.text() and not form.check.isEnabled()
        assert form.provider.isEnabled()  # nothing has to be waited for
        form.url.setText(api.url)
        assert form.check.text() == "Check" and not form.state
    check(form)
    assert form.check.text() == "✓ Done" and form.model.models
    until(lambda: form.check.text() == "Check")
    form.reject()


def test_a_working_agent_cannot_change_its_model(make, api):
    w = make()
    page = add(w, local=api.url)
    change = w.assistant.about.api.change
    w.assistant.set_busy(True, page.conversation)
    w._show_agents_state()
    assert not change.isEnabled() and "Press Stop" in change.toolTip()
    w.assistant.set_busy(False, page.conversation)
    w._show_agents_state()
    assert change.isEnabled() and "starts again" in change.toolTip()


def test_the_provider_keeps_the_keyboard_when_it_changes(make):
    w = make()
    form = open_form(w)
    w.activateWindow()
    form.activateWindow()
    first, _, last = form.provider._group.buttons()
    until(first.hasFocus)
    QTest.mouseClick(last, Qt.MouseButton.LeftButton)
    assert last.hasFocus() and form.provider.currentIndex() == LOCAL
    form.reject()
