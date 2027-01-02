"""Every window that the program draws has the one frame of Bear Design."""

import re
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWebEngineCore import QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit

import bear_harness
from bear_harness.frames import FileList, Notice, Prompt, TitleBar
from bear_harness.theme import C, S
from bear_harness.update_window import UpdateWindow
from bear_harness.updates import Update

from .support import js, spin, until

OWN = re.compile(
    r"\b(QMessageBox|QInputDialog|QFileDialog|QDialog)[(.]get|"
    r"\b(QMessageBox|QInputDialog|QFileDialog)\("
)


def check(window):
    """Its bar with title and ×, its line around, and no frame of the system."""
    spin(0.1)
    bar = window.findChild(TitleBar)
    assert bar.isVisible() and bar.words.text() == window.windowTitle()
    assert bar.height() == S["dialog-title"] and bar.width() > 100
    assert window.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert bar.close_.toolTip() == "Close (Esc)"
    assert not bar.close_.hasFocus()
    picture = window.grab().toImage()
    ratio = picture.devicePixelRatio()
    edge = picture.pixelColor(0, picture.height() // 2)
    inside = picture.pixelColor(
        int(5 * ratio), picture.height() - int(5 * ratio)
    )
    assert (edge.name(), inside.name()) == (C["accent"], C["panel"])


def front(kind=QDialog):
    window = QApplication.activeModalWidget()
    return window if isinstance(window, kind) else None


def answering(work):
    """Do this with the next question, which stops everything else."""
    seen = []

    def look():
        seen.append(front())
        work(seen[0])

    QTimer.singleShot(200, look)
    return seen


def test_nothing_is_drawn_by_the_system():
    for file in Path(bear_harness.__file__).parent.glob("*.py"):
        if file.name != "frames.py":
            assert not OWN.search(file.read_text("utf-8")), file.name


def test_windows_of_the_program(make):
    w = make()
    for show in (w.about, w.add_site, w.open_settings, w.browse_project):
        show()
        window = until(front)
        check(window)
        QTest.keyClick(window, Qt.Key.Key_Escape)
        until(lambda: front() is None)
    w.browse_project()
    assert isinstance(until(front), FileList)
    front().findChild(TitleBar).close_.click()
    until(lambda: front() is None)


def test_words_that_come_later_ask_for_one_right_size(make, sizes):
    """The size that Windows corrected from 470x147 to 470x162."""
    w = make()
    text = "No release has been published yet. This copy comes from Git. " * 3
    window = UpdateWindow(w, lambda: Update(text, command="git pull"))
    window.show()
    low = window.height()
    until(lambda: window.command.isVisible())
    spin(0.1)
    assert window.height() > low
    assert window.words.height() >= window.words.heightForWidth(
        window.words.width()
    )
    window.resize(window.width(), low)  # that this is noticed at all
    assert sizes.pop().startswith("Check for updates")
    window.reject()
    window.deleteLater()


def test_a_question_deletes_nothing_by_enter(make):
    w = make()
    w._chat.agent.kept = True
    w.remove_agent()
    box = until(lambda: front(Notice))
    check(box)
    words = [b.text().replace("&", "") for b in box.buttons()]
    assert sorted(words) == ["Cancel", "Remove"]
    remove = next(b for b in box.buttons() if "Remove" in b.text())
    cancel = next(b for b in box.buttons() if "Cancel" in b.text())
    assert remove.x() < cancel.x() < box.width() - S["dialog-margin"]
    QTest.keyClick(box, Qt.Key.Key_Return)
    until(lambda: front() is None)
    assert w._chat.agent.kept


def test_prompts_say_what_they_do(make):
    w = make()

    def type_and_go(window):
        check(window)
        field = window.findChild(QLineEdit)
        QTest.keyClicks(field, "12")
        QTest.keyClick(field, Qt.Key.Key_Return)

    seen = answering(type_and_go)
    assert Prompt(w, "Go to line", "Line:", "Go").number(3, 1, 50) == 12
    assert seen[0].okButtonText() == "Go"
    answering(type_and_go)
    assert Prompt(w, "New file", "Name:", "Create").text() == "12"
    answering(lambda window: window.reject())
    assert Prompt(w, "Sign in", "Account:", "Sign in").choice(["a"]) is None
    answering(lambda window: window.reject())
    assert Prompt(w, "New file", "Name:", "Create").text() is None


def test_git_forms_begin_at_their_first_field(make):
    w = make()
    w.show_git()
    until(lambda: not w.git.busy)
    w.git.actions["init"].trigger()
    form = until(front)
    check(form)
    assert form.fields["branch"].hasFocus()
    QTest.keyClick(form.fields["branch"], Qt.Key.Key_Tab)
    assert form.apply.hasFocus()
    QTest.keyClick(form.apply, Qt.Key.Key_Tab)
    assert form.cancel.hasFocus()
    form.reject()


def test_a_page_opened_by_a_website_says_whose_it_is(make):
    w = make()
    may = QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows
    w.browser.web.site_page.settings().setAttribute(may, True)
    until(lambda: js(w, "location.host"))
    js(w, "void window.open('/', '_blank', 'width=300')")
    popup = until(lambda: w.findChild(QDialog, "popup"))
    until(lambda: popup.windowTitle().startswith("127.0.0.1"))
    bar = popup.findChild(TitleBar)
    assert bar.isVisible() and bar.words.text() == popup.windowTitle()
    page = popup.findChild(QWebEngineView)
    assert page.y() >= bar.geometry().bottom() and page.isVisible()
    bar.close_.click()
    until(lambda: not w.findChild(QDialog, "popup"))
    js(w, "void window.open('/', '_blank', 'width=300')")
    until(lambda: w.findChild(QDialog, "popup"))
    w.close()  # with one still open, this once ended the program
