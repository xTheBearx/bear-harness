"""Manage browser and file tabs, project switches and the debug log."""

from pathlib import Path

from PySide6.QtWidgets import QApplication

from bear_harness.protocol import ASKED, KNOW_FIRST
from bear_harness.sites import Site
from bear_harness.window import MainWindow

from .support import EDIT, js, log_text, names, teach, until


def test_new_chat_opens_a_tab_with_its_own_conversation(make, server):
    w = make()
    teach(w, server)
    server.replies += ["Answer one.", "Answer two.", "Answer three."]
    w.send("first")
    until(lambda: "Answer one." in log_text(w) and not w._busy)
    first = w.browser.web
    w.assistant.reset.click()
    second = w.browser.web
    assert second is not first and w.browser.pages() == [first, second]
    assert w.tabs.page() in w.editor.pages()  # the code stays in front
    assert w.assistant.conversations.currentWidget() is second.conversation
    until(lambda: w.report.get("input") == "found")
    w.show_chat()
    assert w.tabs.page() is second
    w.send("second")
    assert w.tabs.closer(first).isEnabled()
    assert not w.tabs.closer(second).isEnabled()  # the AI is at work in it
    until(lambda: "Answer two." in log_text(w) and not w._busy)
    assert (
        "@@tool" in server.received[1]
    )  # a new chat gets the instructions again

    _return_to_first_chat(w, server, first, second)


def _return_to_first_chat(w, server, first, second):
    w.tabs.choose(first)
    assert w.browser.web is first
    assert w.assistant.conversations.currentWidget() is first.conversation
    until(lambda: w.report.get("input") == "found")
    w.send("third")
    until(lambda: "Answer three." in log_text(w) and not w._busy)
    # By now there is another agent, which this one is told about once.
    note, _, request = server.received[2].rpartition("\n\n")
    assert note.startswith(f"{KNOW_FIRST}\nYou are fake, and")
    assert request == f"{ASKED}\nthird"

    w.tabs.closer(first).click()
    assert (
        w.browser.pages() == [second]
        and w.browser.web is second is w.tabs.page()
    )
    w.tabs.closer(second).click()
    third = w.tabs.page()
    assert (
        w.browser.pages() == [third] and third is not second
    )  # never without a chat
    until(lambda: w.report.get("input") == "found")
    assert "closed" not in log_text(w)


def test_each_browser_tab_has_its_own_website(make, server):
    w = make()
    teach(w, server)
    Site(
        name="other",
        url=server.url,
        submit="auto",
        min_delay=0,
        stable_seconds=0.6,
        reply='[data-role="assistant"]',
    ).save()
    w._list_kinds()
    assert [a.text() for a in w.kinds.actions() if a.text()] == [
        "Code window",
        "Browser window: duck",
        "Browser window: fake",
        "Browser window: other",
        "Debug log",
    ]
    first = w.browser.web
    next(a for a in w.kinds.actions() if a.text().endswith("other")).trigger()
    second = w.tabs.page()
    _check_website_selection(w, server, first, second)


def _check_website_selection(w, server, first, second):
    assert (
        w.browser.pages() == [first, second]
        and w.browser.sites.currentText() == "other"
    )
    assert w.site.name == w.assistant.website.text() == "other"
    until(lambda: w.report.get("input") == "found")
    server.replies += ["From the other one.", "From the first one."]
    w.send("one")
    until(lambda: "From the other one." in log_text(w) and not w._busy)
    w.tabs.choose(first)
    assert w.browser.sites.currentText() == "fake" == w.site.name
    until(lambda: w.report.get("input") == "found")
    w.send("two")
    until(lambda: "From the first one." in log_text(w) and not w._busy)
    assert w.assistant.conversations.currentWidget() is first.conversation

    w.browser.sites.setCurrentIndex(w.browser.sites.findText("other"))
    w.browser.sites.activated.emit(w.browser.sites.currentIndex())
    third = w.tabs.page()
    w.report = {}
    w.backend.surveyed.emit(
        first.driver, {"input": "found"}
    )  # late news of the old chat
    assert not w.report
    assert w.browser.pages() == [third, second] and third.site_name == "other"
    assert third.conversation is not second.conversation


def test_code_windows_are_named_after_their_file(make, project):
    (project / "b & c.vhd").write_text("x\n")
    w = make()
    pane, chat = w.editor, w.tabs.page
    w.show_code()
    blank = w.tabs.page()
    assert names(w)[0] == "Code" and not w.tabs.closer(blank).isVisibleTo(
        w.tabs
    )
    pane.open(project / "a.vhd")
    assert (
        names(w)[0] == "a.vhd" and len(pane.pages()) == 1
    )  # in the empty window
    pane.open(project / "b & c.vhd")
    assert names(w)[:2] == ["a.vhd", "b && c.vhd"]
    pane.open(project / "a.vhd")
    assert (
        w.tabs.page() is pane.current() and pane.current().path.name == "a.vhd"
    )
    pane.current().insertPlainText("x")
    assert names(w)[0] == "a.vhd *"
    pane.current().undo()
    _check_blank_and_proposed_tabs(w, project, pane, chat)


def _check_blank_and_proposed_tabs(w, project, pane, chat):
    w._list_kinds()
    w.kinds.actions()[0].trigger()
    assert (
        names(w)[:3] == ["a.vhd", "b && c.vhd", "Code"]
        and w.tabs.page() is pane.pages()[2]
    )
    assert not pane.view() and pane.can_close()
    pane.close_page()
    w.show_chat()
    assert chat() in w.browser.pages()
    pane.show_diff(project / "a.vhd", "a\n", "b\n")
    assert names(w)[:3] == ["a.vhd", "a.vhd (proposed)", "b && c.vhd"]
    assert w.tabs.page() is pane.diff and not w.tabs.closer(pane.diff)
    pane.close_diff()
    assert w.tabs.page().path.name == "a.vhd"
    for _ in range(2):
        pane.close_page()
    assert (
        names(w)[0] == "Code"
        and w.tabs.page() is pane.pages()[0]
        and not pane.can_close()
    )


def test_changing_the_project_starts_every_chat_afresh(make, server, tmp_path):
    w = make()
    Site(name="other", url=server.url).save()
    w.add_browser("other")
    w.add_browser("fake")
    old = w.browser.pages()
    w.editor.open(w.project / "a.vhd")
    (new := tmp_path / "next").mkdir()
    w.switch_project(new)
    now = w.browser.pages()
    assert sorted(p.site_name for p in now) == ["fake", "other"] and not set(
        now
    ) & set(old)
    assert (
        w._chat.site_name == "fake"
        and w._chat in now
        and not w.editor.editors()
    )
    assert w.editor.projects.currentText() == str(new.resolve())
    until(
        lambda: (
            w.report.get("input") == "found"
            and w.backend.workspace.project == new.resolve()
        )
    )


def test_broken_website_file_does_not_stop_the_window(app, project, make):
    from bear_harness.sites import home

    w = make()
    file = home() / "sites" / "fake.toml"
    file.write_text("url = ")
    chat = w._chat
    w.open_site("fake")
    assert w._chat is chat and "fake.toml" in log_text(w)
    w.saved.sync()
    again = MainWindow(project)
    try:
        assert again.site.name == "duck" and "fake.toml" in log_text(again)
    finally:
        again.close()


def test_debug_log_tells_what_happened_without_the_words(make, server, project):
    from bear_harness.record import log

    log.clear()
    (project / "a.vhd").write_text("  q <= d;\n")
    w = make()
    teach(w, server)
    log.clear()
    server.replies += [EDIT, "All done, the secret word is swordfish."]
    js(
        w,
        "console.warn('page says hello', 'https://x.example/a?k=1', "
        "'abcdefghij0123456789klmn')",
    )
    w.send("Please hide the marmalade")
    until(lambda: w.assistant.approval)
    w.assistant.allow.emit(w.assistant.approval)
    until(lambda: "swordfish" in log_text(w) and not w._busy)
    w.show_debug()
    w.show_debug()
    assert names(w).count("Debug log") == 1 and w.tabs.page() is w.debug
    assert (
        w.panes.currentWidget() is w.debug
        and not w.editor.bar.menus.isEnabled()
    )
    w.debug.describe_page.emit()
    until(lambda: "asked for by the user" in w.debug.view.toPlainText())
    _check_private_log(w, project)
    _check_log_copy(w, project)


def _check_private_log(w, project):
    text = w.debug.view.toPlainText()
    for part in (
        "Bear Harness 0.",
        "Website fake",
        "entered by value",
        "as it should",
        "read_file",
        "edit_file: ",
        "approval asked",
        "approval allowed",
        "turn     over",
        "Last reply",
        "Message box, in ",
        "Warning: page says hello https://x.example/...",
    ):
        assert part in text, part
    for secret in (
        "marmalade",
        "swordfish",
        "q <= ",
        str(project),
        str(Path.home()),
    ):
        assert secret not in text, secret


def _check_log_copy(w, project):
    w.debug.words.setChecked(True)
    text = w.debug.view.toPlainText()
    assert (
        "marmalade" in text
        and "swordfish" in text
        and str(project) not in text.split("| ")[0]
    )
    w.debug.words.setChecked(False)
    w.debug.copy.click()
    copied = QApplication.clipboard().text()
    assert "entered by value" in copied and "marmalade" not in copied
    w.tabs.closer(w.debug).click()
    assert w.debug not in w.tabs.pages() and w.tabs.page() in w.editor.pages()


def test_debug_log_describes_the_page_after_a_problem(make, server):
    from bear_harness.record import log

    w = make(reply_timeout=1)
    teach(w, server)
    log.clear()
    js(w, "f.onsubmit = () => false")
    w.send("anyone there")
    until(lambda: "No reply arrived" in log_text(w))
    until(lambda: "after the problem" in log.text())
    text = log.text()
    assert "error    No reply arrived." in text and "Message box, in " in text
    assert "anyone there" not in text and "anyone there" in log.text(
        private=True
    )
