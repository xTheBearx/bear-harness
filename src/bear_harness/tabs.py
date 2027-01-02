"""The tab bar at the top of the window."""

from __future__ import annotations

import html
from collections.abc import Iterable

from PySide6.QtCore import QEvent, QPoint, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QTabBar, QWidget

from .theme import S, close_button
from .ui import AT_WORK, clean

MARKS = {
    "◐": ", at work",
    "⚠": ", needs you",
    "✓": ", done",
    "✕": ", ended with a problem",
}


class Tabs(QTabBar):
    """One tab for each page: a file, a proposed change or a chat with a
    website."""

    updated = Signal()
    chosen = Signal(object)  # the page that is in front now
    menu_wanted = Signal(object, QPoint)

    def __init__(self) -> None:
        super().__init__(objectName="maintabs")
        self.setDrawBase(False)
        self.setIconSize(QSize(S["rail"], S["icon"]))
        self.setAccessibleName("Open tabs")
        self.setFixedHeight(S["tab-row"])
        self._trail: list[QWidget] = []
        self._next: list[QWidget] = []
        self._navigating = False
        self._pressed = None
        self._marks: dict[QWidget, str] = {}  # a sign before the name
        self.setExpanding(False)
        self.setMovable(True)
        self.setElideMode(Qt.TextElideMode.ElideRight)
        self._used: list[QWidget] = []  # the one used last is at the end
        self.currentChanged.connect(self._changed)

    def pages(self) -> list[QWidget]:
        return [self.tabData(i) for i in range(self.count())]

    def page(self) -> QWidget | None:
        """The page in front."""
        return self.tabData(self.currentIndex()) if self.count() else None

    def add(
        self,
        page: QWidget,
        name: str,
        on_close=None,
        after: QWidget | None = None,
    ) -> None:
        """Add a tab without going to it."""
        pages = self.pages()
        blocker = QSignalBlocker(self)
        index = self.insertTab(
            pages.index(after) + 1 if after in pages else len(pages), ""
        )
        self.setTabData(index, page)
        if on_close:
            close = close_button(lambda: on_close(page))
            self.setTabButton(index, QTabBar.ButtonPosition.RightSide, close)
        blocker.unblock()
        self.name(page, name)
        if self.count() == 1:
            self._trail.append(page)
        self.updated.emit()

    def name(self, page: QWidget, name: str, tip: str = "") -> None:
        index, name = self.pages().index(page), clean(name)
        short = name
        if len(name) > 28:
            short = "…" + name[-27:] if tip else name[:27] + "…"
        short = f"{self._marks.get(page, '')} {short}".lstrip()
        self.setTabText(index, short.replace("&", "&&"))
        self.setTabToolTip(index, html.escape(clean(tip or name)))
        state = MARKS.get(self._marks.get(page, ""), "")
        self.setAccessibleTabName(index, name + state)
        if close := self.closer(page):
            close.setAccessibleName(f"Close {name}")
            self._show_close(close)

    def mark(self, page: QWidget, sign: str) -> None:
        """Show the state of a page before its name."""
        old = self._marks.get(page, "")
        if sign == old:
            return
        self._marks[page] = sign
        index = self.pages().index(page)
        text = self.tabText(index).removeprefix(f"{old} " if old else "")
        self.setTabText(index, f"{sign} {text}".lstrip())
        name = self.accessibleTabName(index).removesuffix(MARKS.get(old, ""))
        self.setAccessibleTabName(index, name + MARKS.get(sign, ""))

    def set_icon(self, page: QWidget, icon: QIcon) -> None:
        if page in self.pages():
            self.setTabIcon(self.pages().index(page), icon)

    def closer(self, page: QWidget) -> QWidget | None:
        return self.tabButton(
            self.pages().index(page), QTabBar.ButtonPosition.RightSide
        )

    def choose(self, page: QWidget) -> None:
        if page not in self.pages():
            return
        index = self.pages().index(page)
        if self.isTabEnabled(index):
            switching_views = not self.isTabVisible(index)
            self.setTabVisible(index, True)
            self.setCurrentIndex(index)
            if switching_views:
                # Changing the visible set inside currentChanged can leave Qt
                # using the previous view's tab offsets. Invalidate its layout.
                self.setExpanding(True)
                self.setExpanding(False)

    def latest(self, pages: Iterable[QWidget]) -> QWidget | None:
        """The one of these that was used last."""
        pages = list(pages)
        used = [p for p in self._used if p in pages]
        return used[-1] if used else pages[-1] if pages else None

    def remove(self, page: QWidget) -> None:
        """Go to another page first if this one is in front."""
        blocker = QSignalBlocker(self)
        self.removeTab(self.pages().index(page))
        blocker.unblock()
        self._used = [p for p in self._used if p is not page]
        self._trail = [p for p in self._trail if p is not page]
        self._next = [p for p in self._next if p is not page]
        self._marks.pop(page, None)
        self.updated.emit()

    @staticmethod
    def _show_close(close: QWidget) -> None:
        close.setToolTip(
            f"{html.escape(close.accessibleName())} (Ctrl+W)"
            if close.isEnabled()
            else AT_WORK
        )

    def keep_open(self, locked: Iterable[QWidget]) -> None:
        """Keep these pages from being closed, and only these."""
        locked = list(locked)
        for page in self.pages():
            if close := self.closer(page):
                close.setEnabled(page not in locked)
                self._show_close(close)
        self.updated.emit()

    def _changed(self, _index: int) -> None:
        if page := self.page():
            self._used = [p for p in self._used if p is not page] + [page]
            if not self._navigating:
                self._trail = self._trail[-99:] + [page]
                self._next.clear()
            self.chosen.emit(page)
            self.updated.emit()

    def destination(self, forward: bool) -> QWidget | None:
        pages = self.pages()
        for page in reversed(self._next if forward else self._trail[:-1]):
            if (
                page is not self.page()
                and page in pages
                and self.isTabEnabled(pages.index(page))
            ):
                return page
        return None

    def navigate(self, forward: bool) -> None:
        if not (page := self.destination(forward)):
            return
        source, target = (
            (self._next, self._trail) if forward else (self._trail, self._next)
        )
        while source[-1] is not page:
            target.append(source.pop())
        if forward:
            target.append(source.pop())
        self._navigating = True
        try:
            self.choose(page)
        finally:
            self._navigating = False

    def event(self, event) -> bool:
        if event.type() in (
            QEvent.Type.WindowDeactivate,
            QEvent.Type.UngrabMouse,
        ):
            self._pressed = None
        return super().event(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.MiddleButton:
            self._pressed = self.tabData(self.tabAt(event.position().toPoint()))
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.MiddleButton:
            page, self._pressed = self._pressed, None
            index = self.tabAt(event.position().toPoint())
            if page and index >= 0 and page is self.tabData(index):
                close = self.closer(page)
                if close and close.isEnabled() and not close.isHidden():
                    close.click()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:
        """A right-click on a tab, or the menu key for the one in front."""
        keyboard = event.reason() == event.Reason.Keyboard
        index = self.currentIndex() if keyboard else self.tabAt(event.pos())
        if index >= 0:
            place = self.tabRect(index).center() if keyboard else event.pos()
            self.menu_wanted.emit(self.tabData(index), self.mapToGlobal(place))

    def tabSizeHint(self, index: int) -> QSize:
        size = super().tabSizeHint(index)
        return QSize(min(size.width(), 260), size.height())
