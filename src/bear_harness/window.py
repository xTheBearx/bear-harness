"""The main window."""

from __future__ import annotations

import html
import re
from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QUrl
from PySide6.QtGui import (
    QDesktopServices,
    QGuiApplication,
    QKeySequence,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSizePolicy,
    QSplitter,
    QStackedLayout,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import delete

from .assistant import AssistantPanel, ChangesCard
from .backend import Approval, Backend
from .chat import LABELS
from .debug import DebugPane, package_version
from .dialogs import AddSite, Settings
from .driver import Driver, ExtensionDriver, WindowDriver
from .editor import EditorPane, FileEditor
from .editor_io import Source
from .git_view import GitPane
from .menus import icon
from .navigation import Commands, Views
from .paste import PasteDriver
from .preferences import settings
from .record import log
from .sites import PLACES, Site, SiteError, load_site, site_names
from .tabs import Tabs
from .theme import (
    Combo,
    Dot,
    Elided,
    S,
    app_icon,
    button,
    changed,
    label,
    panel,
    row,
)
from .tools import Change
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
}


DRIVERS = {
    "edge": WindowDriver,
    "extension": ExtensionDriver,
    "copy": PasteDriver,
}


class AwayTab(QWidget):
    """The tab of a chat that is not shown in this window."""

    def __init__(self, site: Site | None) -> None:
        super().__init__()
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

    def arrange(self, width):
        columns = len(self.parts)
        while columns > 1:
            if columns == 3 and len(self.parts) == 4:
                columns = 2  # two balanced rows of status controls
            if columns == 2 and len(self.parts) == 3:
                # Keep the website and browser selectors together. Give the
                # address its own full row, including back and reload.
                widths = [w.minimumSizeHint().width() for w in self.parts]
                need = max(widths[0] + widths[2], widths[1])
                if need + 3 * S["gap"] <= width:
                    break
                columns -= 1
                continue
            need = sum(
                max(w.minimumSizeHint().width() for w in self.parts[i::columns])
                for i in range(columns)
            )
            if need + (columns + 1) * S["gap"] <= width:
                break
            columns -= 1
        if columns == self.columns:
            return
        self.columns = columns
        for i, widget in enumerate(self.parts):
            self.grid.setColumnStretch(i, int(i == self.stretch % columns))
            if columns == 2 and len(self.parts) == 3:
                position = ((0, 0, 1, 1), (1, 0, 1, 2), (0, 1, 1, 1))[i]
                self.grid.addWidget(widget, *position)
            else:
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

    def __init__(self, tabs: Tabs) -> None:
        super().__init__()
        self.tabs = tabs
        self.profiles = Profiles()
        self.sites = Combo()
        self.sites.setAccessibleName("Website")
        self.add = button("Add website…")
        self.address = QLineEdit()
        self.address.setAccessibleName("Website address")
        self.address.setPlaceholderText("Website address")
        self.address.returnPressed.connect(self._go)
        keep = self.address.sizePolicy()
        keep.setRetainSizeWhenHidden(True)  # so "Open in" stays where it is
        self.address.setSizePolicy(keep)
        self.place = Combo()
        self.place.setAccessibleName("Open in")
        for key, name in PLACES.items():
            self.place.addItem(name, key)
        self.place.setMinimumContentsLength(max(map(len, PLACES.values())) - 3)
        self.retry = button("Retry card")
        self.back = button("", lambda: self.web and self.web.back())
        self.reload = button("", lambda: self.web and self.web.reload())
        for part, name in ((self.back, "Back"), (self.reload, "Reload")):
            part.setToolTip(name)
            part.setAccessibleName(name)
        self._icons()
        changed(QApplication.instance()).connect(self._icons)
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
        self.views = QStackedWidget(objectName="centre")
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
                row(label("Open in", dim=True), self.place),
            ],
            1,
        )
        layout.addWidget(self.address_bar)
        self.strip = PageBar([*strip, row(None, self.outlines, self.detect)], 3)
        layout.addWidget(self.strip)
        layout.addWidget(self.views, 1)

    def _icons(self) -> None:
        self.back.setIcon(icon("back"))
        self.reload.setIcon(icon("reload"))

    def pages(self) -> list[WebTab | AwayTab]:
        """The browser windows, in the order of their tabs."""
        return [p for p in self.tabs.pages() if self.views.indexOf(p) >= 0]

    @property
    def chat(self) -> WebTab | AwayTab | None:
        """The browser window used last. The assistant works in this one."""
        return self.views.currentWidget()

    @property
    def web(self) -> WebTab | None:
        return self.chat if isinstance(self.chat, WebTab) else None

    def open(
        self, site: Site | None, on_close, after: QWidget | None = None
    ) -> WebTab | AwayTab:
        """Add a tab without going to it."""
        if site and site.open_in == "app":
            page = WebTab(site.name, self.profiles.get(site.name), site.url)
            page.titleChanged.connect(
                lambda title: self.tabs.name(page, title or site.name)
            )
            page.iconChanged.connect(
                lambda icon: self.tabs.set_icon(page, icon)
            )
            page.urlChanged.connect(lambda _url: self.show_address())
        else:
            page = AwayTab(site)
        pages = self.pages()
        self.views.addWidget(page)
        self.tabs.add(
            page,
            site.name if site else "Browser",
            on_close,
            after or (pages[-1] if pages else None),
        )
        return page

    def remove(self, page: WebTab | AwayTab) -> None:
        self.tabs.remove(page)
        self.views.removeWidget(page)
        if isinstance(page, WebTab):
            page.blockSignals(True)
        page.dispose()

    def show_page(self, page: WebTab | AwayTab, place: str) -> None:
        self.views.setCurrentWidget(page)
        here = isinstance(page, WebTab)
        self.sites.setCurrentIndex(self.sites.findText(page.site_name))
        self.place.setCurrentIndex(self.place.findData(place))
        self.strip.setVisible(place not in ("copy", ""))
        self.retry.setVisible(place not in ("copy", ""))
        self.retry.setText("Retry card" if here else "Reopen")
        self.retry.setToolTip(
            "Ask for your smart card or certificate again"
            if here
            else "Connect to it again"
        )
        for widget in (self.back, self.reload, self.address):
            widget.setVisible(here)
        self.show_address()
        self.address_bar.arrange(self.width())

    def _go(self) -> None:
        if self.web:
            self.web.load(QUrl.fromUserInput(self.address.text().strip()))

    def show_address(self) -> None:
        self.address.setText(
            self.web.url().toDisplayString() if self.web else ""
        )
        self.address.setCursorPosition(0)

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
        for popup in self.window().findChildren(QDialog, "popup"):
            delete(popup)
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
            pick.setEnabled(not picking or part == picking)
        self.strip.arrange(self.width())


def setup_problem(
    project: Path | None, site: Site | None, report: dict | None
) -> str:
    """Explain the first missing prerequisite for sending a request."""
    if not project:
        return "Choose a project folder first."
    if not site:
        return "Choose a website first."
    if not report:
        return "Waiting for the website."
    if not report["on_site"]:
        host = report["host"]
        problem = (
            f"The browser is on {host or 'an empty page'}. If you are "
            "signing in, carry on there. If this is the chat page, press "
            "Pick for the message box."
        )
        if site.open_in == "app" and host.endswith("microsoftonline.com"):
            problem += (
                ' For a work account, set "Open in" on the browser tab to '
                "Separate Edge window: this window cannot show that the "
                "PC is your company's."
            )
        return problem
    if report["input"] != "found":
        return (
            "The message box was not found. Sign in on the browser tab if "
            "needed, or press Pick there and click the box."
        )
    return ""


class MainWindow(QMainWindow):
    def __init__(self, project: Path | None = None) -> None:
        super().__init__()
        self.setWindowTitle("Bear Harness")
        self.setWindowIcon(app_icon())
        self.saved = settings()
        self._closing = False
        self.project: Path | None = None
        self.known: dict[str, Site] = {}  # the websites that are or were open
        self.report: dict = {}
        self._chat: WebTab | AwayTab | None = (
            None  # the one the assistant works in
        )
        self._picking = ""
        self._busy = False
        self._replacements: dict[Path, tuple[FileEditor, int]] = {}
        self._copied = ""  # the message the user is to paste into the website

        self.backend = Backend()
        self.tabs = Tabs()
        self.editor = EditorPane(self.tabs)
        self.browser = BrowserPane(self.tabs)
        self.debug = DebugPane(self.known.values)
        self.assistant = AssistantPanel()
        self.git = GitPane(self)
        self._normal_assistant = True
        self._build()
        self._connect()

        if geometry := self.saved.value("geometry"):
            self.restoreGeometry(geometry)
        else:
            self.resize(1360, 820)
        if project is None and (last := self.recent()):
            project = Path(last[0])
        if project and project.is_dir():
            self.open_project(project)
        self._fill_projects()
        self._fill_sites()
        self._open_first()
        self._update_tabs()
        self._show_place()
        if not self.assistant.isHidden():
            self.assistant.ask.setFocus()

    @property
    def site(self) -> Site | None:
        """The website of the chat in use."""
        return self.known.get(self._chat.site_name) if self._chat else None

    # --- layout -------------------------------------------------------------

    def _build(self) -> None:
        self.plus = QToolButton(
            objectName="close", text="+", toolTip="Add a window"
        )
        self.plus.setAccessibleName("Add a tab")
        self.plus.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.kinds = QMenu(self.plus)
        self.plus.setMenu(self.kinds)
        self.settings = button("Settings…", self.open_settings)
        self.settings.setToolTip("Settings (Ctrl+,)")
        self.tab_row = panel("bar", row(self.tabs))
        self.tab_row.setFixedHeight(S["tab-row"])
        # Keep covered panes visible. A hidden browser stops painting,
        # which can interrupt replies on some chat sites.
        self.panes = QStackedLayout()
        self.panes.setStackingMode(QStackedLayout.StackingMode.StackAll)
        self.editor.setObjectName("centre")
        self.editor.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.panes.addWidget(self.editor)
        self.panes.addWidget(self.browser)
        self.debug.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.panes.addWidget(self.debug)
        self.panes.addWidget(self.git)
        left = QWidget(objectName="centre")
        column = QVBoxLayout(left)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self.tab_row)
        column.addLayout(self.panes, 1)
        self.editor.raise_()  # the last one added starts on top

        self.splitter = QSplitter()
        self.splitter.setHandleWidth(S["splitter"])
        self.splitter.addWidget(left)
        self.splitter.addWidget(self.assistant)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setSizes([S["page-fit"], S["side-panel-media"]])
        if sizes := self.saved.value("splitter"):
            self.splitter.restoreState(sizes)
        self.assistant.setVisible(
            self.saved.value("assistant", True, type=bool)
        )

        self.light = Dot()
        self.status = Elided("Ready")
        self.place = label(dim=True)
        self.zoom = QToolButton(
            toolTip="Reset zoom (Ctrl+0)", accessibleName="Reset zoom"
        )
        self.zoom.clicked.connect(lambda: self.editor.zoom_by(0))
        self.commands = Commands(self)
        self.setMenuBar(self.commands)
        self.views = Views(self.commands)
        self.views.layout().addWidget(self.plus)
        self.views.layout().addWidget(self.settings)
        self.views.layout().setContentsMargins(S["gap"], 0, S["gap"], 0)
        root = QWidget(objectName="centre")
        whole = QVBoxLayout(root)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.setSpacing(0)
        whole.addWidget(self.views)
        whole.addWidget(self.splitter, 1)
        line = row(
            self.light,
            self.status,
            self.place,
            self.zoom,
            margins=(S["gap-group"], 0, S["gap-group"], 0),
        )
        line.setStretch(1, 1)
        status = panel("status", line)
        status.setFixedHeight(S["status-bar"])
        whole.addWidget(status)
        self.setCentralWidget(root)

    def toggle_assistant(self) -> None:
        self.assistant.setVisible(self.assistant.isHidden())
        if self.git.active:
            self.saved.setValue("git/assistant", not self.assistant.isHidden())
        self.commands.refresh()

    def focus_assistant(self) -> None:
        self.assistant.show()
        self.assistant.ask.setFocus()
        self.commands.refresh()

    def about(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("About Bear Harness")
        box.setIconPixmap(app_icon().pixmap(S["views-bar"], S["views-bar"]))
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(f"Bear Harness {package_version()}")
        box.setInformativeText(
            "An FPGA code editor with an AI assistant.\n\n"
            "Inter and JetBrains Mono NL use the SIL Open Font License."
        )
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.open()

    def help_dialog(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("Using Bear Harness")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText("Choose File → Open project… to start.")
        box.setInformativeText(
            "Use Ctrl+1 for Code, Ctrl+2 for Browser, Ctrl+3 for the "
            "debug log and Ctrl+4 for Git. "
            "Press Ctrl+O to open a file in your project.\n\n"
            "Choose a website in Browser. Use Ctrl+Shift+L to write a request. "
            "Review the files attached to it before pressing Enter. "
            "The assistant sends project information to the site you choose."
        )
        box.addButton(QMessageBox.StandardButton.Close)
        read = box.addButton(
            "Open user guide", QMessageBox.ButtonRole.ActionRole
        )
        read.clicked.connect(
            lambda: QDesktopServices.openUrl(
                QUrl("https://github.com/xTheBearx/bear-harness#readme")
            )
        )
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.open()

    def _connect(self) -> None:
        editor, browser, backend = self.editor, self.browser, self.backend
        self.tabs.chosen.connect(self._chosen)
        self.tabs.updated.connect(self._update_tabs)
        self.kinds.aboutToShow.connect(self._list_kinds)
        editor.projects.activated.connect(
            lambda i: self.switch_project(editor.projects.itemData(i))
        )
        editor.browse.clicked.connect(self.browse_project)
        editor.changed.connect(self._show_place)
        editor.recovery_notice.connect(
            self._recovery_notice, Qt.ConnectionType.QueuedConnection
        )
        editor.attach.connect(self.assistant.add_part)

        self.debug.describe_page.connect(backend.describe_page)
        browser.sites.activated.connect(self._site_chosen)
        browser.add.clicked.connect(self.add_site)
        browser.place.activated.connect(self._move_site)
        browser.retry.clicked.connect(self._retry)
        browser.detect.clicked.connect(backend.detect_again)
        browser.outlines.toggled.connect(backend.set_outlines)
        for part, (_, _, pick) in browser.parts.items():
            pick.clicked.connect(lambda _=False, part=part: self._pick(part))

        panel_ = self.assistant
        panel_.send.connect(self.send)
        panel_.stop.connect(backend.stop)
        panel_.switch.connect(self._undo)
        panel_.ask.naming.connect(backend.list_files)
        panel_.new_chat.connect(self.new_chat)
        panel_.read_again.connect(self._read_again)
        panel_.allow.connect(self._allow)
        panel_.always.connect(self._always)
        panel_.decline.connect(self._decline)
        panel_.use_copied.connect(lambda: self._use_copied(True))
        panel_.copy_again.connect(lambda: self._copy(self._copied))

        backend.said.connect(panel_.add_said)
        backend.did.connect(self._did)
        backend.failed.connect(panel_.add_problem)
        backend.changed.connect(self._files_changed)
        backend.listed.connect(panel_.ask.set_names)
        backend.unsent.connect(self._unsent)
        backend.hinted.connect(self._say)
        backend.asked.connect(self._asked)
        backend.answered.connect(self._answered)
        backend.send_wanted.connect(self._press_send)
        backend.copied.connect(self._copy)
        backend.copied_wanted.connect(self._want_copied)
        backend.working.connect(self._working)
        backend.surveyed.connect(self._surveyed)
        backend.picking.connect(self._picking_changed)
        backend.site_changed.connect(self._site_found)
        backend.servers.connect(panel_.servers.setText)

        cancel = QShortcut(QKeySequence("Escape"), self)
        cancel.activated.connect(self._escape)

    def focusNextPrevChild(self, forward: bool) -> bool:
        # StackAll keeps the site rendering during a reply. Skip the
        # covered views that Qt would otherwise include in the tab order.
        focus = QApplication.focusWidget()
        if (
            not hasattr(self, "panes")
            or not focus
            or focus.window() is not self
        ):
            return super().focusNextPrevChild(forward)
        current = self.panes.currentWidget()
        covered = [
            w
            for w in (self.editor, self.browser, self.debug, self.git)
            if w is not current
        ]
        widget = focus
        while True:
            widget = (
                widget.nextInFocusChain()
                if forward
                else widget.previousInFocusChain()
            )
            if widget is focus:
                return False
            if (
                widget.focusPolicy() & Qt.FocusPolicy.TabFocus
                and widget.isVisible()
                and widget.isEnabled()
                and widget.window() is self
                and not any(
                    pane is widget or pane.isAncestorOf(widget)
                    for pane in covered
                )
            ):
                reason = Qt.FocusReason
                widget.setFocus(
                    reason.TabFocusReason
                    if forward
                    else reason.BacktabFocusReason
                )
                return True

    def _escape(self) -> None:
        if self._picking:
            self.backend.cancel_pick()
        elif self.git.active and self.git.filter.hasFocus():
            self.git.filter.clear()
        elif self.editor.find_bar.isAncestorOf(QApplication.focusWidget()):
            self.editor.hide_find()

    # --- tabs ---------------------------------------------------------------

    def _chosen(self, page: QWidget) -> None:
        chat, code = page in self.browser.pages(), page in self.editor.pages()
        self.panes.setCurrentWidget(
            self.browser if chat else self.editor if code else page
        )
        if self.git.active != (page is self.git):
            if page is self.git:
                self._normal_assistant = not self.assistant.isHidden()
                self.assistant.setVisible(
                    self._busy
                    or self.saved.value("git/assistant", False, type=bool)
                )
                self.git.setFocus()
            else:
                self.assistant.setVisible(self._normal_assistant or self._busy)
            self.git.activate(page is self.git)
        self._update_tabs()
        if chat:
            self._use_chat(page)
        self._show_place()

    def _update_tabs(self) -> None:
        # One model, but only show documents belonging to the selected view.
        if self._closing:
            return
        current = self.panes.currentWidget()
        special = current in (self.debug, self.git)
        pages = [current] if special else current.pages()
        for i, page in enumerate(self.tabs.pages()):
            self.tabs.setTabVisible(i, page in pages)
        single_blank = (
            current is self.editor
            and len(pages) == 1
            and not self.editor.view()
        )
        self.tab_row.setVisible(not special and not single_blank)
        self.commands.refresh()
        self.views._icons()

    def show_code(self) -> None:
        self.tabs.choose(self.tabs.latest(self.editor.pages()))

    def show_chat(self) -> None:
        self.tabs.choose(self._chat)

    def _list_kinds(self) -> None:
        """What the + next to the tabs can add."""
        self.kinds.clear()
        self.kinds.addAction(
            "Code window", lambda: self.tabs.choose(self.editor.new_window())
        )
        self.kinds.addSeparator()
        for name in site_names():
            action = self.kinds.addAction(
                f"Browser window: {name}",
                lambda name=name: self.add_browser(name),
            )
            action.setEnabled(not self._busy)
        self.kinds.addSeparator()
        self.kinds.addAction("Debug log", self.show_debug)

    def show_git(self) -> None:
        if self.git not in self.tabs.pages():
            self.tabs.add(self.git, "Git")
        self.tabs.choose(self.git)

    def show_debug(self) -> None:
        if self.debug not in self.tabs.pages():
            self.tabs.add(self.debug, "Debug log", self._close_debug)
            self.debug.start()
        self.tabs.choose(self.debug)

    def _close_debug(self, _page: QWidget) -> None:
        self.debug.stop()
        if self.tabs.page() is self.debug:
            self.tabs.choose(
                self.tabs.latest(
                    p for p in self.tabs.pages() if p is not self.debug
                )
            )
        self.tabs.remove(self.debug)

    def _say(self, text: str, color: str = "accent") -> None:
        self.status.setText(text)
        self.light.set(color)

    def _recovery_notice(self, message: str) -> None:
        if self._closing:
            return
        self._say(message, "warn")
        self.assistant.add_problem(message, False)

    def _show_place(self) -> None:
        self.zoom.setVisible(
            self.panes.currentWidget() is self.editor
            and bool(self.editor.view())
        )
        self.zoom.setText(f"{self.editor.zoom_percent} %")
        if self.panes.currentWidget() is self.git:
            status = self.git.status
            self.place.setText(
                f"{status['ahead']} ahead  ·  {status['behind']} behind"
                if status.get("upstream")
                else "Git"
            )
            return
        editor = self.editor.current()
        if self.panes.currentWidget() is not self.editor or not editor:
            self.place.setText("")
            return
        cursor = editor.textCursor()
        ending = "CRLF" if editor.newline == "\r\n" else "LF"
        self.place.setText(
            f"Ln {cursor.blockNumber() + 1}, Col "
            f"{cursor.positionInBlock() + 1}     "
            f"{editor.language.name}     {editor.encoding.upper()}     {ending}"
        )

    # --- project ------------------------------------------------------------

    def recent(self) -> list[str]:
        value = self.saved.value("projects") or []
        value = [value] if isinstance(value, str) else value
        return [p for p in value if Path(p).is_dir()]

    def _fill_projects(self) -> None:
        projects = self.editor.projects
        projects.clear()
        for path in self.recent():
            projects.addItem(path, Path(path))
        projects.setCurrentIndex(
            projects.findText(str(self.project)) if self.project else -1
        )
        projects.setToolTip(html.escape(str(self.project or "")))

    def browse_project(self) -> None:
        start = str(self.project or Path.home())
        dialog = QFileDialog(self, "Open project", start)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setFileMode(QFileDialog.FileMode.Directory)
        dialog.setOption(QFileDialog.Option.DontUseNativeDialog)
        dialog.setOption(QFileDialog.Option.ShowDirsOnly)
        dialog.fileSelected.connect(
            lambda folder: self.switch_project(Path(folder))
        )
        dialog.open()

    def switch_project(self, folder: Path) -> None:
        if self._busy or not folder.is_dir():
            self._say(
                "Wait for the assistant."
                if self._busy
                else "Choose an existing folder."
            )
            return
        folder = folder.resolve()
        if (
            folder != self.project
            and self.git.may_leave_project()
            and self.editor.settle_unsaved("The project is about to change.")
        ):
            self.editor.close_all()
            self.open_project(folder)
            # The conversations so far are about the old project.
            for name in {p.site_name for p in self.browser.pages()}:
                self.reopen(name)
        self._fill_projects()

    def open_project(self, folder: Path) -> None:
        self.project = folder.resolve()
        text = str(self.project)
        self.saved.setValue(
            "projects", [text, *(p for p in self.recent() if p != text)][:10]
        )
        log.project = text
        self.editor.set_project(self.project)
        self.git.set_project(self.project)
        self.backend.set_project(self.project)
        self._fill_projects()
        self._check()

    # --- browser windows: each one is a chat with its own conversation ------

    def _fill_sites(self) -> None:
        sites = self.browser.sites
        sites.clear()
        sites.addItems(site_names())
        sites.setCurrentIndex(
            sites.findText(self._chat.site_name) if self._chat else -1
        )

    def _open_first(self) -> None:
        """Open the website used last. If its file is broken, open another
        one."""
        problems, site = [], None
        for name in dict.fromkeys(
            [self.saved.value("site", "duck"), "duck", *site_names()]
        ):
            try:
                site = load_site(name) if name in site_names() else None
            except SiteError as e:
                problems.append(str(e))
            if site:
                break
        self._use_chat(self._open(site))
        for problem in problems:
            self.assistant.add_problem(problem, False)

    def _open(
        self, site: Site | None, after: QWidget | None = None
    ) -> WebTab | AwayTab:
        if site:
            self.known[site.name] = site
        page = self.browser.open(site, self.close_chat, after)
        page.conversation = self.assistant.open_conversation()
        if self._chat:
            self.assistant.show_conversation(self._chat.conversation)
        return page

    def _use_chat(self, page: WebTab | AwayTab) -> None:
        """Let the assistant work in this chat."""
        if page is self._chat:
            return
        self._chat, self.report = page, {}
        site = self.site
        self.browser.show_page(page, site.open_in if site else "")
        self.assistant.show_conversation(page.conversation)
        self.assistant.website.setText(page.site_name)
        if site:
            self.saved.setValue("site", site.name)
        self.backend.set_site(site, page.driver)
        self._check()

    def _load(self, name: str) -> Site | None:
        try:
            return load_site(name)
        except SiteError as e:
            self.assistant.add_problem(str(e), False)
            return None

    def _away(self, name: str) -> AwayTab | None:
        """The tab of a website outside this window. There is one, as it has one
        window."""
        pages = (
            p
            for p in self.browser.pages()
            if isinstance(p, AwayTab) and p.site_name
        )
        return next((p for p in pages if p.site_name == name), None)

    def _replace(self, old: WebTab | AwayTab, site: Site) -> None:
        """Start a new chat in the place of another."""
        used, front = old is self._chat, old is self.tabs.page()
        self.backend.forget(
            old.driver
        )  # first, as two windows cannot share a profile
        new = self._open(site, after=old)
        if front:
            self.tabs.choose(new)
        elif used:
            self._use_chat(new)
        self._drop(old)

    def _drop(self, page: WebTab | AwayTab) -> None:
        self.assistant.close_conversation(page.conversation)
        self.browser.remove(page)

    def open_site(self, name: str) -> None:
        """Start a chat with a website in the browser window used last."""
        if self._busy:
            return
        if (away := self._away(name)) and away is not self._chat:
            self._go_to(away)
        elif site := self._load(name):
            self._replace(self._chat, site)
        self._fill_sites()

    def _go_to(self, page: WebTab | AwayTab) -> None:
        """Go to a browser window, or only use it if a code window is in
        front."""
        if self.tabs.page() in self.browser.pages():
            self.tabs.choose(page)
        else:
            self._use_chat(page)

    def _site_chosen(self, index: int) -> None:
        name = self.browser.sites.itemText(index)
        if name != self._chat.site_name:
            self.open_site(name)

    def reopen(self, name: str) -> None:
        """Close all chats with a website and start one afresh."""
        pages = [p for p in self.browser.pages() if p.site_name == name]
        if not pages or not (site := self._load(name)):
            return
        keep = self._chat if self._chat in pages else pages[-1]
        for page in pages:
            if page is not keep:
                self.backend.forget(page.driver)
                self._drop(page)
        self._replace(keep, site)

    def new_chat(self) -> None:
        if self._busy or not self.site:
            return
        if away := self._away(self.site.name):
            old, away.conversation = (
                away.conversation,
                self.assistant.open_conversation(),
            )
            self.assistant.close_conversation(old)
            self._working(True)
            self.backend.new_window_tab()
        else:
            self._go_to(self._open(self.site))

    def add_browser(self, name: str) -> None:
        """Add a browser window and go to it."""
        if self._busy:
            return
        self._fill_sites()
        if away := self._away(name):
            self.tabs.choose(away)
            self.new_chat()
        elif site := self._load(name):
            self.tabs.choose(self._open(site))

    def close_chat(self, page: WebTab | AwayTab) -> None:
        if self._busy:
            return
        rest = [p for p in self.browser.pages() if p is not page]
        if not rest:
            if self.site:  # the assistant always has a chat
                self._replace(page, self.site)
            return
        after = self.tabs.latest(rest)
        self.backend.forget(page.driver)
        if page is self.tabs.page():
            self.tabs.choose(after)
        elif page is self._chat:
            self._use_chat(after)
        self._drop(page)

    def add_site(self) -> None:
        dialog = AddSite(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.accepted.connect(lambda: self.add_browser(dialog.site.name))
        dialog.open()

    def open_settings(self) -> None:
        if not (site := self.site):
            return
        dialog = Settings(self, site, load_async=True)

        def applied():
            if not dialog.site_changed and not dialog.tools_changed:
                return
            old = self.known.get(site.name, site)
            self.known[site.name] = dialog.site
            if dialog.site.url != old.url:
                self.reopen(site.name)
            else:
                self.backend.update_site(dialog.site)
            if dialog.tools_changed:
                self.backend.reload_servers()

        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.applied.connect(applied)
        dialog.open()

    def _move_site(self) -> None:
        place, site = self.browser.place.currentData(), self.site
        if site and place != site.open_in:
            site.open_in = place
            site.save()
            self.reopen(site.name)

    def _retry(self) -> None:
        if not self.site:
            return
        if self.browser.web:
            self.browser.retry_card(self.site)
            page, self._chat = self._chat, None
            self._use_chat(page)
        else:
            self.reopen(self.site.name)

    def _site_found(self, site: Site) -> None:
        if site.name in self.known:
            self.known[site.name] = site
            site.save()

    def _surveyed(self, driver: Driver, report: dict) -> None:
        if not self._chat or driver is not self._chat.driver:
            return  # it was on its way while the user went to another tab
        if report.get("closed"):
            self.report = {}
        elif not report.get("loading"):
            self.report = report
            self.browser.show_report(report)
        self._check()

    def _check(self) -> None:
        """Say what is still needed before a request can be sent."""
        problem = setup_problem(self.project, self.site, self.report)
        self.assistant.set_problem(problem)
        self.commands.refresh()
        if not self._busy and not self._picking:
            self._say(
                "Setup needed" if problem else "Ready",
                "warn" if problem else "ok",
            )

    # --- picking ------------------------------------------------------------

    def _pick(self, part: str) -> None:
        if self._picking:
            self.backend.cancel_pick()
        else:
            self.backend.pick(part)

    def _picking_changed(self, part: str) -> None:
        self._picking = part
        self.browser.show_picking(part)
        if part:
            what = {
                "input": "message box",
                "send": "send button",
                "reply": "latest reply",
            }[part]
            self._say(
                f"Click the {what} on the page. The click is caught, so "
                f"nothing is sent"
            )
        else:
            self._check()

    # --- the AI's turn ------------------------------------------------------

    def send(self, text: str) -> None:
        if self.git.writing or self.git.conflict.dirty():
            self._say(
                "Finish the Git operation or stage your edited result first.",
                "warn",
            )
            return
        if not self.editor.settle_unsaved(
            "The AI works on the files as they are on disk."
        ):
            return
        self.assistant.ask.clear()
        self.assistant.add_you(text)
        self._working(
            True
        )  # at once, so the tab cannot be changed before the turn starts
        self.backend.send(text, self.assistant.take_parts())

    def _unsent(self, text: str, parts: list) -> None:
        """Give a request back that did not reach the website."""
        if not self.assistant.ask.toPlainText():
            self.assistant.ask.setPlainText(text)
        for part in parts:
            self.assistant.add_part(part)

    def _read_again(self) -> None:
        if (
            not self._busy
            and not self.git.writing
            and not self.git.conflict.dirty()
        ):
            self._working(True)
            self.backend.read_again()

    def _working(self, busy: bool) -> None:
        self._busy = busy
        self.assistant.set_busy(busy)
        self.git.update_actions()
        if not busy and self.git.active:
            self.git.refresh()
        editor, browser = self.editor, self.browser
        for widget in (
            editor.projects,
            editor.browse,
            browser.sites,
            browser.add,
            browser.place,
            browser.retry,
            self.settings,
        ):
            widget.setEnabled(not busy)
        self.tabs.lock(
            p for p in browser.pages() if busy and p is not self._chat
        )
        self._replacements.clear()
        self.editor.refresh_files_async()
        if busy:
            self._say("Waiting for the AI")
        else:
            self._check()

    def _did(self, text: str, result: str, ok: bool) -> None:
        self.assistant.add_did(text, result, ok)
        self.editor.refresh_files_async()

    def _asked(self, approval: Approval) -> None:
        self.assistant.show()
        summary = ""
        if approval.change:
            view = self.editor.show_diff(*approval.change)
            summary = (
                f"{view.added} added, {view.removed} removed. Shown in the "
                f"editor."
            )
        self.assistant.show_approval(approval, summary)
        self._say("Waiting for your approval")

    def _answered(self) -> None:
        self.editor.close_diff()
        self.assistant.close_approval()
        self._say("Waiting for the AI")

    def _may_replace(self, approval: Approval) -> bool:
        """Check that allowing a change would not lose unsaved work in the
        editor."""
        if self.editor.saving:
            self._say("Wait for the files to finish saving.")
            return False
        editor = (
            self.editor.editor_for(approval.change[0])
            if approval.change
            else None
        )
        if not editor or not editor.dirty:
            return True
        box = QMessageBox(self)
        box.setWindowTitle("Bear Harness")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(f"You have unsaved changes in {editor.path.name}.")
        box.setInformativeText("Allowing this change discards them.")
        discard = box.addButton(
            "Discard mine and allow", QMessageBox.ButtonRole.DestructiveRole
        )
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        if box.clickedButton() is not discard:
            return False
        # Permission is not proof that the tool wrote the file. The turn can
        # fail or be cancelled, and the user can keep typing in the meantime.
        self._replacements[editor.path] = (editor, editor.document().revision())
        return True

    def _files_changed(self, changes: list[Change]) -> None:
        for change in changes:
            if not (pending := self._replacements.pop(change.path, None)):
                continue
            editor, revision = pending
            if (
                self.editor.editor_for(change.path) is editor
                and editor.document().revision() == revision
                and not editor.saving
                and change.after is not None
            ):
                try:
                    editor.load(Source.from_bytes(change.after))
                except OSError as exc:
                    self.editor.warn(str(exc))
        self.assistant.add_changes(changes)

    def _allow(self, approval: Approval) -> None:
        if self._may_replace(approval):
            self.backend.answer(approval.id, None)

    def _always(self, approval: Approval) -> None:
        if self._may_replace(approval):
            self.backend.always_allow(approval)

    def _decline(self, approval: Approval, reason: str) -> None:
        text = (
            f"The user declined this and said: {reason}"
            if reason
            else "The user declined this."
        )
        self.backend.answer(approval.id, text)

    def _newer(self, change: Change) -> bool:
        """Whether a file has work in it from after this change."""
        editor = self.editor.editor_for(change.path)
        return not change.expected() or bool(editor and editor.dirty)

    def _undo(self, card: ChangesCard, changes: list[Change]) -> None:
        """Undo what the AI did to some files, or do it again."""
        if self.editor.saving:
            self._say("Wait for the files to finish saving.")
            return
        redo, done = changes[0].undone, []
        verb = "Redo" if redo else "Undo"
        try:
            newer = ", ".join(c.name for c in changes if self._newer(c))
            if newer and not self.editor.confirm(
                f"{newer} changed again after this. {verb} anyway and lose "
                f"what is newer?",
                f"{verb} anyway",
            ):
                return
            # Backwards, so that a folder made for new files is empty when the
            # first one goes.
            for change in changes if redo else reversed(changes):
                change.switch()
                done.append(change)
                self.editor.show_disk(change.path)
        except OSError as e:
            self.editor.warn(str(e))
        card.refresh()
        self.backend.switched([c for c in changes if c in done])

    def _press_send(self, wanted: bool, name: str) -> None:
        self.assistant.show_press_send(wanted, name)
        if wanted:
            self.show_chat()
            what = f'"{name}"' if name else "send"
            self._say(f"Waiting for you to press {what} on the page")
        else:
            self._say("Waiting for the AI")

    # --- copy and paste -----------------------------------------------------

    def _copy(self, text: str) -> None:
        self._copied = text
        QGuiApplication.clipboard().setText(text)

    def _want_copied(self, wanted: bool) -> None:
        self.assistant.show_copied(wanted)
        changed = QGuiApplication.clipboard().dataChanged
        if wanted:
            self._say("Waiting for you to copy the AI's reply")
            changed.connect(self._clipboard_changed)
        else:
            changed.disconnect(self._clipboard_changed)

    def _clipboard_changed(self) -> None:
        # A finished tool call can only be the reply. Anything else waits for
        # the button.
        text = QGuiApplication.clipboard().text()
        if "@@tool" in text and re.search(r"(?m)^\W*@@end", text):
            self._use_copied(False)

    def _use_copied(self, asked: bool) -> None:
        text = QGuiApplication.clipboard().text()
        own, found = ("".join(t.split()) for t in (self._copied, text))
        if found and not (own and own[:200] in found):
            self.backend.use_copied(text)
        elif asked:
            self.assistant.add_problem(
                "Copy the AI's reply on the website first.", False
            )

    # --- window -------------------------------------------------------------

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if (
            event.type() == QEvent.Type.ActivationChange
            and self.isActiveWindow()
            and hasattr(self, "editor")
            and not self._closing
        ):
            self.editor.refresh_files_async()

    def closeEvent(self, event) -> None:
        if not self.git.may_leave_project() or not self.editor.settle_unsaved(
            "Bear Harness is about to close."
        ):
            event.ignore()
            return
        self._closing = True
        self.git.shutdown()
        self.editor.finish_recovery()
        self.editor.cancel_opens()
        self.saved.setValue(
            "assistant",
            self._normal_assistant
            if self.git.active
            else not self.assistant.isHidden(),
        )
        self.saved.setValue("splitter", self.splitter.saveState())
        self.saved.setValue("geometry", self.saveGeometry())
        self.saved.sync()
        self.backend.close()
        self.tabs.blockSignals(True)
        for page in self.browser.pages():
            self.browser.remove(page)
        self.browser.profiles.dispose()
        event.accept()
