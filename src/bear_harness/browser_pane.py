"""Browser tabs, responsive page bars and website detection indicators."""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QGridLayout,
    QLineEdit,
    QSizePolicy,
    QStackedLayout,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import delete

from .api_chat import ApiDriver
from .chat import LABELS
from .driver import ExtensionDriver, WindowDriver
from .menus import icon
from .outside_chat import OutsideDriver
from .paste import PasteDriver
from .send_switch import SendSwitch
from .sites import PLACES, PROGRAM, Site
from .tabs import Tabs
from .theme import Combo, Dot, S, allow, button, changed, explain, label, row
from .webview import Profiles, WebTab

STATES = {
    "found": ("ok", "Found"),
    "waiting": ("idle", "No reply yet"),
    "hidden": ("accent", "Not on the page now"),
    "missing": ("warn", "Not found"),
}
# Normal on the way to the first reply: these parts show up one after the other.
LATER = {
    ("send", "missing"): ("dim", "Shows after typing"),
    ("send", "hidden"): ("dim", "Shows after typing"),
    ("reply", "missing"): ("dim", "After first message"),
}

ELSEWHERE = {
    "edge": "This website is open in its own Edge window.\n\n"
    "Sign in there, and keep that window open. Everything else works the "
    "same from here.",
    "extension": "This website is open in your everyday browser.\n\n"
    "Press Allow there to connect. That gives this program access to the "
    "whole browser,\n"
    "with everything you are signed in to. It uses only this website's tab.",
    "copy": "You carry the messages: paste each one into the AI's chat, "
    "then copy its reply.\n\n"
    "Open the website in any browser and start a new chat there. Then "
    "type your request here.",
    "api": "This agent works through an API, so it has no page.\n\n"
    "Type your request in the Assistant panel. Its model, key and cost are "
    "on the About page there.",
    PROGRAM: "This agent is a program of its own on this computer, so it has "
    "no page.\n\n"
    "Type your request in the Assistant panel. How it is started and what it "
    "may do is on the About page there.",
}

DRIVERS = {
    "edge": WindowDriver,
    "extension": ExtensionDriver,
    "copy": PasteDriver,
    "api": ApiDriver,
    PROGRAM: OutsideDriver,
}


class AwayTab(QWidget):
    """The tab of a chat that is not shown in this window."""

    conversation = None  # what the Assistant shows for this chat
    agent = None  # who works in this chat

    def __init__(self, site: Site | None) -> None:
        super().__init__(objectName="centre")
        # A page at work may be behind this one.
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.site_name = site.name if site else ""
        self.driver = DRIVERS[site.open_in](site) if site else None
        words = label(
            ELSEWHERE[site.open_in] if site else "Choose a website above.",
            dim=True,
        )
        words.setWordWrap(True)
        words.setAlignment(Qt.AlignmentFlag.AlignCenter)
        column = QVBoxLayout(self)
        column.addStretch(1)
        column.addWidget(words)
        if site and site.open_in == "copy":
            visit = button(
                "Open the website",
                lambda: QDesktopServices.openUrl(QUrl(site.url)),
            )
            column.addWidget(visit, alignment=Qt.AlignmentFlag.AlignCenter)
        column.addStretch(1)

    def dispose(self) -> None:
        self.deleteLater()


class Elsewhere(QWidget):
    """Stands for a page that is open in a window of its own."""

    def __init__(self, bring_back) -> None:
        super().__init__(objectName="centre")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        words = label("This page is open in a window of its own.", dim=True)
        self.back = button("Show it here", bring_back)
        column = QVBoxLayout(self)
        column.addStretch(1)
        for widget in (words, self.back):
            column.addWidget(widget, alignment=Qt.AlignmentFlag.AlignCenter)
        column.addStretch(1)


class PageBar(QFrame):
    """Keep whole groups of browser controls together as the pane narrows."""

    def __init__(self, groups, stretch: int) -> None:
        super().__init__(objectName="strip")
        self.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.parts = []
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(
            S["gap"], S["field-pad"], S["gap"], S["field-pad"]
        )
        self.grid.setSpacing(S["gap"])
        self.stretch = stretch
        self.columns = 0
        for group in groups:
            widget = QWidget()
            widget.setLayout(group)
            self.parts.append(widget)
        self.arrange(S["page-fit"])

    def _required_width(self, columns: int) -> int:
        widths = [part.minimumSizeHint().width() for part in self.parts]
        content = sum(max(widths[i::columns]) for i in range(columns))
        return content + (columns + 1) * S["gap"]

    def arrange(self, width):
        columns = len(self.parts)
        while columns > 1 and self._required_width(columns) > width:
            columns -= 1
            if columns == 3 and len(self.parts) == 4:
                columns = 2  # two balanced rows of controls
        if columns == self.columns:
            return
        self.columns = columns
        for i, widget in enumerate(self.parts):
            self.grid.setColumnStretch(i, int(i == self.stretch % columns))
            self.grid.addWidget(widget, i // columns, i % columns)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange(event.size().width())


class BrowserPane(QWidget):
    """The browser windows: each has a tab of its own, holds one chat and has
    its own website.

    They share the buttons, and the strip that shows which parts of the page are
    known.
    """

    wanted = Signal(object)  # a page to take back from its own window

    def __init__(self, tabs: Tabs) -> None:
        super().__init__()
        self.tabs = tabs
        self._pages: list[WebTab | AwayTab] = []
        self._front: WebTab | AwayTab | None = None
        self._lent: dict[QWidget, Elsewhere] = {}  # pages in other windows
        self.profiles = Profiles()
        self._selectors()
        self.retry = button("Retry card")
        self.back = button("", lambda: self.web and self.web.back())
        self.reload = button("", lambda: self.web and self.web.reload())
        for part, name in ((self.back, "Back"), (self.reload, "Reload")):
            part.setToolTip(name)
            part.setAccessibleName(name)
        self._icons()
        changed(QApplication.instance()).connect(self._icons)
        strip = self._page_status()
        self._layout(strip)

    def _layout(self, strip):
        self.views = QStackedWidget(objectName="centre")
        # Covered pages can stay visible, see keep_running.
        self.views.layout().setStackingMode(
            QStackedLayout.StackingMode.StackAll
        )
        self.views.setAttribute(
            Qt.WidgetAttribute.WA_StyledBackground
        )  # the editor is behind it
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.address_bar = PageBar(
            [
                row(label("Website", dim=True), self.sites, self.add),
                row(self.back, self.reload, self.retry, self.address),
                row(label("Open in", dim=True), self.place, None),
                row(label("Send by", dim=True), self.sender, None),
            ],
            1,
        )
        layout.addWidget(self.address_bar)
        self.strip = PageBar([*strip, row(None, self.outlines, self.detect)], 3)
        layout.addWidget(self.strip)
        layout.addWidget(self.views, 1)

    def _page_status(self):
        self.detect = button("Detect again")
        self.outlines = button("Outlines", toggle=True)
        self.outlines.setChecked(True)
        self.parts = {}
        strip = []
        for part, name in LABELS.items():
            light, state, pick = (
                Dot(),
                label("Looking", dim=True),
                button("Pick"),
            )
            pick.setCheckable(True)
            pick.setAccessibleName(f"Pick {name.lower()}")
            pick.setToolTip(f"Pick the {name.lower()} on the page")
            self.parts[part] = (light, state, pick)
            state.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
            )
            strip.append(row(light, label(name, strong=True), state, pick))
        return strip

    def _selectors(self):
        self.sites = Combo()
        self.sites.setAccessibleName("Website")
        self.sites.setMinimumContentsLength(9)
        self.add = button("Add website…")
        self.address = QLineEdit()
        self.address.setAccessibleName("Website address")
        self.address.setPlaceholderText("Website address")
        self.address.setMinimumWidth(S["card-min"] - S["rail"])
        self.address.returnPressed.connect(self._go)
        keep = self.address.sizePolicy()
        keep.setRetainSizeWhenHidden(True)  # so "Open in" stays where it is
        self.address.setSizePolicy(keep)
        self.place = Combo()
        self.place.setAccessibleName("Open in")
        for key, name in PLACES.items():
            self.place.addItem(name, key)
        self.place.setMinimumContentsLength(max(map(len, PLACES.values())) - 6)
        self.sender = SendSwitch()

    def _icons(self) -> None:
        self.back.setIcon(icon("back"))
        self.reload.setIcon(icon("reload"))

    def pages(self) -> list[WebTab | AwayTab]:
        """The browser windows, in the order of their tabs."""
        return [p for p in self.tabs.pages() if p in self._pages]

    @property
    def chat(self) -> WebTab | AwayTab | None:
        """The browser window used last. The assistant works in this one."""
        return self._front

    @property
    def web(self) -> WebTab | None:
        return self.chat if isinstance(self.chat, WebTab) else None

    @property
    def away(self) -> bool:
        """Whether the chat in front is in a window of its own."""
        return isinstance(self.chat, AwayTab)

    def open(
        self, site: Site | None, on_close, after: QWidget | None = None
    ) -> WebTab | AwayTab:
        """Add a tab without going to it."""
        if site and site.open_in == "app":
            page = WebTab(site.name, self.profiles.get(site.name), site.url)
            page.titleChanged.connect(lambda _title: self.name_tab(page))
            page.iconChanged.connect(
                lambda icon: self.tabs.set_icon(page, icon)
            )
            page.urlChanged.connect(lambda _url: self.show_address())
        else:
            page = AwayTab(site)
        pages = self.pages()
        self._pages.append(page)
        self.views.addWidget(page)
        self.tabs.add(
            page,
            site.name if site else "Browser",
            on_close,
            after or (pages[-1] if pages else None),
        )
        return page

    def name_tab(self, page: WebTab | AwayTab) -> None:
        """Call the tab of an agent with a name by that, and others by what
        the page says."""
        title = page.title() if isinstance(page, WebTab) else ""
        title = title or page.site_name or "Browser"
        known = page.agent and page.agent.kept
        self.tabs.name(page, f"{page.agent.name}: {title}" if known else title)

    def lend(self, page: WebTab | AwayTab) -> None:
        """Let a page be shown in a window of its own."""
        stand = Elsewhere(lambda: self.wanted.emit(page))
        self._lent[page] = stand
        self.views.addWidget(stand)
        self.views.removeWidget(page)
        self._show_front()

    def take_back(self, page: WebTab | AwayTab) -> None:
        if stand := self._lent.pop(page, None):
            self.views.addWidget(page)
            self.views.removeWidget(stand)
            stand.hide()
            stand.deleteLater()
            self._show_front()

    def lent(self, page: QWidget) -> bool:
        return page in self._lent

    def _show_front(self) -> None:
        if self._front:
            front = self._lent.get(self._front, self._front)
            self.views.setCurrentWidget(front)
        for page, stand in self._lent.items():
            stand.setVisible(page is self._front)

    def remove(self, page: WebTab | AwayTab) -> None:
        self.take_back(page)
        self._pages.remove(page)
        if page is self._front:
            self._front = None
        self.tabs.remove(page)
        self.views.removeWidget(page)
        if isinstance(page, WebTab):
            page.blockSignals(True)
        page.dispose()

    def show_page(self, page: WebTab | AwayTab, place: str) -> None:
        self._front = page
        self._show_front()
        here = isinstance(page, WebTab)
        self.address_bar.setVisible(place != "api")
        self.sites.setCurrentIndex(self.sites.findText(page.site_name))
        self.place.setCurrentIndex(self.place.findData(place))
        self.strip.setVisible(place not in ("copy", "api", ""))
        self.retry.setVisible(place not in ("copy", "api", ""))
        self.retry.setText("Retry card" if here else "Reopen")
        explain(
            self.retry,
            "Ask for your smart card or certificate again"
            if here
            else "Connect to it again",
        )
        for widget in (self.back, self.reload, self.address):
            widget.setVisible(here)
        self.show_address()
        self.address_bar.arrange(self.width())

    def keep_running(self, busy: list[QWidget]) -> None:
        """Let pages at work paint behind the one in front.

        A hidden browser stops painting, which can interrupt replies on some
        chat sites. Idle ones are hidden, as they would only cost time.
        """
        for page in self.pages():
            if not self.lent(page):
                page.setVisible(page is self.chat or page in busy)

    def keep_awake(self, busy: list[QWidget]) -> None:
        """Let pages at work go on while the window is minimised. They would
        be told that nobody sees them and could stop showing the reply."""
        for page in busy:
            if isinstance(page, WebTab) and page.site_page:
                page.site_page.setVisible(True)

    def _go(self) -> None:
        if self.web:
            self.web.load(QUrl.fromUserInput(self.address.text().strip()))

    def show_address(self) -> None:
        self.address.setText(
            self.web.url().toDisplayString() if self.web else ""
        )
        self.address.setCursorPosition(0)

    def close_popups(self) -> None:
        """Their pages use the profile of their website."""
        for popup in self.window().findChildren(QDialog, "popup"):
            delete(popup)

    def retry_card(self, site: Site) -> None:
        """Open the site's tabs again so that the browser asks for a certificate
        again."""
        tabs = [
            p
            for p in self.pages()
            if isinstance(p, WebTab) and p.site_name == site.name
        ]
        urls = [
            t.url().toString()
            if t.url().host() in site.hosts and t.title()
            else site.url
            for t in tabs
        ]
        self.close_popups()
        for tab in tabs:
            tab.drop_page()
        profile = self.profiles.renew(site.name)
        for tab, url in zip(tabs, urls, strict=True):
            tab.open(profile, url)

    def show_report(self, report: dict) -> None:
        for part, (light, state, _) in self.parts.items():
            color, text = (
                LATER.get((part, report[part])) or STATES[report[part]]
            )
            light.set(color)
            state.setText(text)
        self.strip.arrange(self.width())

    def show_picking(self, picking: str) -> None:
        for part, (_, _, pick) in self.parts.items():
            pick.setChecked(part == picking)
            pick.setText("Cancel (Esc)" if part == picking else "Pick")
            allow(
                pick,
                not picking or part == picking,
                "Finish the pick that is open, or press Esc.",
            )
        self.strip.arrange(self.width())
