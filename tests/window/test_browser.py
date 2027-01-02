"""Browser interaction, picking elements, authentication and clipboard modes."""

import os
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bear_harness.record import log
from bear_harness.sites import Site, load_site
from bear_harness.window import MainWindow

from .support import EDIT, js, log_text, spin, teach, until


def test_decline_with_a_reason_and_command_approval(make, server, project):
    w = make()
    teach(w, server)
    server.replies += [
        "~~~~\n@@tool run_command\n@@command\necho hi > out.txt\n@@end\n~~~~",
        "Ok.",
    ]
    w.send("Run it")
    until(lambda: w.assistant.approval)
    assert (
        w.assistant.approval.detail == "echo hi > out.txt"
        and w.editor.diff is None
    )
    w.assistant.ask.setPlainText("use make instead")
    QTest.keyClick(w.assistant.ask, Qt.Key.Key_Return)
    until(lambda: "Ok." in log_text(w))
    assert (
        "use make instead" in server.received[1]
        and not (project / "out.txt").exists()
    )


def test_manual_send_and_stop(make, server):
    w = make(submit="manual")
    teach(w, server)
    server.replies += ["Fine.", "late", "Next one."]
    w.send("hello")
    until(lambda: w.assistant.conversation.cards.get("send"))
    spin(1)
    assert server.received == [] and w.tabs.page() is w.browser.web
    js(w, "document.querySelector('[type=submit]').click()")
    until(lambda: "Fine." in log_text(w) and not w._busy)
    assert "send" not in w.assistant.conversation.cards

    server.delay = 2
    w.send("slow")
    until(lambda: w.assistant.conversation.cards.get("send"))
    js(w, "document.querySelector('[type=submit]').click()")
    spin(0.8)
    w.assistant.stop_button.click()
    until(lambda: "Stopped." in log_text(w) and not w._busy)
    server.delay = 0
    w.send("again")  # must wait for "late" and not mistake it for the answer
    until(lambda: w.assistant.conversation.cards.get("send"))
    js(w, "document.querySelector('[type=submit]').click()")
    until(lambda: "Next one." in log_text(w))
    assert "late" not in log_text(w)


def test_pick_by_clicking(make, server):
    w = make("?plain")
    _show_unrecognized_replies(w, server)
    w.browser.parts["reply"][2].click()
    until(lambda: w._picking == "reply")
    spin(0.5)
    _click_element(w, ".from-it pre")
    until(lambda: "your own" in w.status.text())
    spin(0.5)
    _click_element(w, ".from-me .body")
    until(lambda: not w._picking)
    assert load_site("fake").reply == "div.from-it"

    w.browser.parts["send"][2].click()
    until(lambda: w._picking == "send")
    spin(0.5)
    before = len(server.received)
    _click_element(w, "[type=submit]")
    until(lambda: not w._picking)
    assert len(server.received) == before  # the click was caught

    w.browser.parts["input"][2].click()
    until(lambda: w._picking == "input")
    w.browser.parts["input"][2].click()  # pressing Pick again cancels
    until(lambda: not w._picking)


def _show_unrecognized_replies(w, server):
    until(lambda: w.report.get("input") == "found")
    server.replies += ["one", "two\n~~~~\ncode\n~~~~\nlast"]
    for _ in range(2):
        js(
            w,
            "box.value = 'hi'; document.querySelector('[type=submit]').click()",
        )
        spin(0.8)
    assert w.report["reply"] == "missing"
    w.show_chat()


def _click_element(w, selector):
    x, y = js(
        w,
        f"(r => [r.x + 8, r.y + "
        f"6])([...document.querySelectorAll('{selector}')]"
        ".at(-1).getBoundingClientRect())",
    )
    target = w.browser.web.focusProxy()
    QTest.mouseMove(target, QPoint(int(x), int(y)))
    QTest.mouseClick(
        target, Qt.MouseButton.LeftButton, pos=QPoint(int(x), int(y))
    )


def test_website_lines_stay_out_of_the_terminal(make, server, capfd):
    w = make()
    js(w, "console.warn('a wide event was sent')")
    until(lambda: "a wide event was sent" in log.text())
    assert "wide event" not in "".join(capfd.readouterr())


def test_rich_text_box_and_iframe(make, server):
    w = make("?rich", input="#box", reply='[data-role="assistant"]')
    until(lambda: w.report.get("input") == "found")
    server.replies += ["Rich reply."]
    w.send("line one\n\n  line two <b> & q")
    until(lambda: "Rich reply." in log_text(w) and not w._busy)
    assert "line one\n\n  line two <b> & q" in server.received[0]

    Site(
        name="framed",
        url=server.url + "framed",
        submit="auto",
        min_delay=0,
        stable_seconds=0.6,
        reply='[data-role="assistant"]',
    ).save()
    w.open_site("framed")
    until(lambda: w.report.get("input") == "found")
    assert load_site("framed").frame == "localhost"

    Site(
        name="nested", url=server.url + "nested", submit="auto"
    ).save()  # a frame in a frame
    w.open_site("nested")
    until(lambda: w.report.get("input") == "found")
    assert load_site("nested").frame == "localhost"


def test_never_types_on_sign_in_pages_or_other_hosts(make, server):
    w = make("login")
    spin(2.5)
    assert w.report["input"] == "missing" and load_site("fake").input == ""
    w.browser.address.setText(server.url.replace("127.0.0.1", "localhost"))
    w.browser.address.returnPressed.emit()
    until(lambda: not w.report.get("on_site"))
    assert (
        "localhost" in w.assistant.notice.text()
        and not w.assistant.send_button.isEnabled()
    )


def test_limits_and_missing_replies_are_reported(make, server):
    w = make(blocked="#limit", reply_timeout=1)
    teach(w, server)
    js(
        w,
        "box.addEventListener('input', () => box.value = "
        "box.value.slice(0, 5))",
    )
    w.send("longer than five")
    until(lambda: "whole message" in log_text(w) and not w._busy)
    w.open_site("fake")
    until(
        lambda: (
            w.report.get("input") == "found"
            and w.assistant.send_button.isEnabled()
        )
    )
    js(
        w,
        "f.onsubmit = () => { log.innerHTML = '<p id=limit>Limit "
        "reached</p>'; return false }",
    )
    w.send("hey")
    until(lambda: "usage limit" in log_text(w))


@pytest.fixture
def separate_browser():
    path = os.environ.get("BEAR_HARNESS_BROWSER") or "/opt/pw-browsers/chromium"
    if not Path(path).is_file():
        pytest.skip("set BEAR_HARNESS_BROWSER to Edge, Chrome or Chromium")
    return path


def test_separate_browser_window(make, server, separate_browser):
    path = separate_browser
    w = make(
        open_in="edge",
        browser=path,
        browser_args=["--headless=new", "--no-sandbox"],
        reply='[data-role="assistant"]',
    )
    until(lambda: w.report.get("input") == "found", 30)
    server.replies += ["From the other window."]
    w.send("hello")
    until(lambda: "From the other window." in log_text(w) and not w._busy)
    server.replies += ["In a new tab."]
    w.new_chat()
    until(lambda: not w._busy and w.report.get("input") == "found", 20)
    assert len(w.backend.chat.driver._browser.contexts[0].pages) == 2
    w.send("again")
    until(lambda: "In a new tab." in log_text(w))
    assert len(server.received) == 2
    process = w.backend.chat.driver._process
    process.terminate()
    until(lambda: "closed" in log_text(w))


def test_new_chat_never_uses_the_old_tab_while_loading(
    make, server, separate_browser
):
    path = separate_browser
    server.go_on.set()
    w = make(
        "slow",
        open_in="edge",
        browser=path,
        browser_args=["--headless=new", "--no-sandbox"],
        reply='[data-role="assistant"]',
    )
    until(lambda: w.report.get("input") == "found", 30)
    server.go_on.clear()
    w.new_chat()
    until(lambda: len(w.backend.chat.driver._browser.contexts[0].pages) == 2)
    spin(2)
    assert (
        w.report.get("input") != "found"
    )  # the old tab has a message box, the new one not yet
    server.go_on.set()
    until(lambda: w.report.get("input") == "found", 20)
    server.replies.append("In the new tab.")
    w.send("again")
    until(lambda: "In the new tab." in log_text(w))


def test_separate_window_waits_for_sign_in(make, server, separate_browser):
    """The browser takes no connection while a page waits for a card or PIN."""
    path = separate_browser
    w = make(
        "slow",
        open_in="edge",
        browser=path,
        browser_args=["--headless=new", "--no-sandbox"],
    )
    until(
        lambda: w.backend.chat, 10
    )  # connected, although the site has not answered yet
    assert w.report.get("input") != "found"
    server.go_on.set()
    until(lambda: w.report.get("input") == "found", 20)
    assert not w.assistant._problem


def _install_badge(card_site, monkeypatch):
    from PySide6.QtNetwork import QSsl, QSslCertificate, QSslKey

    from bear_harness import webview

    get, asked, answers = webview.Profiles.get, [], [False, True]

    def with_card(self, name):
        new = name not in self._open
        profile = get(self, name)
        for pem, key in card_site.badge if new else ():
            rsa = QSslKey(key.read_bytes(), QSsl.KeyAlgorithm.Rsa)
            profile.clientCertificateStore().add(
                QSslCertificate.fromPath(str(pem))[0], rsa
            )
        return profile

    def choose(*args):
        names = args[3]  # QInputDialog.getItem choices
        asked.append(names)
        return names[0], answers.pop(0)

    monkeypatch.setattr(webview.Profiles, "get", with_card)
    monkeypatch.setattr(webview.QInputDialog, "getItem", choose)
    return asked


def test_smart_card_is_asked_for_again(app, project, card_site, monkeypatch):
    asked = _install_badge(card_site, monkeypatch)
    Site(name="work", url=card_site.url).save()
    w = MainWindow(project)
    w.show()
    w.open_site("work")
    try:
        until(
            lambda: (
                asked and js(w, "document.body.innerText") == "No certificate"
            )
        )
        # Only the certificate meant for signing in is offered, not the e-mail
        # one.
        assert (
            len(asked[0]) == 1
            and "DOE.JANE (smart card sign-in)" in asked[0][0]
        )
        talk = w.browser.web.conversation
        w.browser.retry.click()
        until(lambda: w.report.get("input") == "found")
        assert len(asked) == 2 and w.browser.web.conversation is talk
    finally:
        w.close()
        w.deleteLater()


def test_copy_and_paste(make, server, project):
    w = make(open_in="copy")
    clipboard = QApplication.clipboard()
    until(lambda: w.report.get("input") == "found")
    w.send("Change a.vhd")
    until(lambda: w.assistant.conversation.cards.get("copy"))
    assert "Change a.vhd" in clipboard.text()
    w.assistant.conversation.cards[
        "copy"
    ].action.click()  # nothing new was copied yet
    assert "Copy the AI's reply" in log_text(w) and w._busy
    clipboard.setText(EDIT)  # a reply with a tool call is taken without a click
    until(lambda: w.assistant.approval)
    w.assistant.allow_button.click()
    until(lambda: "Result 2, edit_file" in clipboard.text())
    assert b'"<b>" & d' in (project / "a.vhd").read_bytes()
    clipboard.setText("All done.")
    spin(0.3)
    assert w._busy
    w.assistant.conversation.cards["copy"].action.click()
    until(lambda: not w._busy)
    assert "All done." in log_text(w) and "~~~~" not in log_text(w)
    assert server.received == []


def test_open_in_is_remembered(make):
    w = make(open_in="copy")
    w.browser.place.setCurrentIndex(w.browser.place.findData("app"))
    w._move_site()
    assert load_site("fake").open_in == "app" and w.browser.web
    until(lambda: w.report.get("input") == "found")
