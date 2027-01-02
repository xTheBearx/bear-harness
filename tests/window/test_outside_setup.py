"""The setup window of outside agents, as Bear Design wants a dialog."""

import os

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QFontInfo, QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QPushButton

from bear_harness.settings_pages import _no_website
from bear_harness.theme import code_font

from .outside import add, check, open_form
from .support import spin, until
from .test_outside import ask


def key(form, *keys):
    for one in keys:
        QTest.keyClick(form.focusWidget() or form, one)
        spin(0.05)


def test_all_of_it_works_by_keyboard(make, stage):
    w = make()
    form = open_form(w, "claude")
    command = form.command.text()
    until(lambda: form.focusWidget() is form.kind.focusProxy())
    spin(0.2)
    key(form, Qt.Key.Key_Right)
    assert form.kind.currentText() == "Codex"
    assert form.command.text() == "codex-acp"
    key(form, Qt.Key.Key_Left, Qt.Key.Key_Tab)
    assert form.focusWidget() is form.command
    form.command.setText(command)
    key(form, Qt.Key.Key_Tab)
    assert form.focusWidget() is form.check
    key(form, Qt.Key.Key_Space)
    until(lambda: form.state == "ok")
    assert form.focusWidget() is form.name
    QTest.keyClicks(form.name, "builder")
    key(form, Qt.Key.Key_Return)
    until(lambda: w.outside_form is None)
    assert w.team[0].name == "builder"
    w.new_outside_agent()
    key(w.outside_form, Qt.Key.Key_Escape)
    assert w.outside_form is None


def test_the_button_shows_its_work(make, stage):
    w = make()
    form = open_form(w, "claude")
    width = form.check.width()
    form.check.click()
    assert form.check.text()[2:] == "Checking…"
    assert not form.check.isEnabled() and "Cancel stops it" in (
        form.problem.text()
    )
    until(lambda: form.state == "ok")
    assert form.check.text() == "✓ Done"
    assert form.check.property("state") == "pass"
    until(lambda: form.check.text() == "Check", 4)
    form.command.setText("no-such-program-here")
    check(form, "bad")
    assert form.check.text() == "✕ Failed" and form.check.hasFocus()
    assert form.check.width() == width
    form.fix.copy.press.click()
    assert form.fix.copy.press.text() == "✓ Copied"
    assert QGuiApplication.clipboard().text() == form.fix.text.text()
    until(lambda: form.fix.copy.press.text() == "Copy", 4)


@pytest.mark.parametrize("how", ["close", "edit"])
def test_a_check_can_be_stopped(make, stage, how):
    """The program that was started for it ends as well."""
    w = make()
    form = open_form(w, "codex")
    stage.sign("silent")
    form.check.click()
    began = stage.folder / "began"
    number = int(until(lambda: began.exists() and began.read_text()))
    if how == "close":
        form.reject()
    else:
        form.command.setText("something else")
        assert form.check.text() == "Check" and form.check.isEnabled()
        assert form.problem.text().startswith("Press Check.")

    def gone():
        try:
            os.kill(number, 0)
        except OSError:
            return True  # no process has this number any more
        return open(f"/proc/{number}/stat").read().split()[2] == "Z"

    until(gone, 8)


def cut_off(form):
    labels = [x for x in form.findChildren(QLabel) if x.isVisible()]
    return [
        x.text()
        for x in labels
        if x.wordWrap() and x.height() < x.heightForWidth(x.width())
    ]


def last_row(form):
    """The texts of the buttons at the bottom, from the left."""
    places = {}
    for one in form.findChildren(QPushButton):
        at = one.mapTo(form, one.rect().topLeft())
        if one.isVisible():
            places.setdefault(at.y(), []).append((at.x(), one.text()))
    return [text for _x, text in sorted(places[max(places)])]


def test_no_words_are_cut_off_and_no_room_is_left(make, stage):
    w = make()
    form = open_form(w, "codex")
    for role in range(form.duty.list.count()):
        form.duty.list.setCurrentIndex(role)
        spin(0.1)
        assert not cut_off(form)
    wanted = form.layout().totalHeightForWidth(form.width())
    assert form.height() - wanted < form.name.height()


def test_it_is_laid_out_like_any_dialog(make, stage):
    w = make()
    form = open_form(w, "codex")
    assert last_row(form) == ["Add agent", "Cancel"]
    assert form.command.height() == form.check.height()
    code = QFontInfo(code_font()).family()
    for field in (form.command, form.fix.text):
        assert QFontInfo(field.font()).family() == code


def test_what_cannot_be_used_says_why(make, stage):
    w = make()
    form = open_form(w, "claude")
    assert form.add.toolTip() == "Press Check first."
    form.reject()
    page = add(w)
    assert w.agents.page.toolTip() == "This agent has no page"
    assert "program on this computer" in _no_website(w.site)
    change = w.assistant.about.outside.change
    stage.plays([["edit", "b.txt", "", "x"]])
    ask(w)
    until(lambda: page.conversation.approval)
    assert not change.isEnabled() and "Press Stop" in change.toolTip()
    w.backend.stop(page.driver)
    until(lambda: change.isEnabled())
