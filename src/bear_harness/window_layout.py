"""Main window construction and signal connections."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QMenu,
    QSplitter,
    QStackedLayout,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .debug import package_version
from .navigation import Commands, Views
from .theme import Dot, Elided, S, button, label, panel, row


class WindowLayoutMixin:
    """Assemble the panes and connect them after all controls exist."""

    def _build(self) -> None:
        self.plus = QToolButton(
            objectName="close", text="+", toolTip="Add a tab"
        )
        self.plus.setAccessibleName("Add a tab")
        self.plus.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.kinds = QMenu(self.plus)
        self.plus.setMenu(self.kinds)
        self.settings = button("Settings…", self.open_settings)
        self.settings.setToolTip("Settings (Ctrl+,)")
        self.tab_row = panel("bar", row(self.tabs))
        self.tab_row.setFixedHeight(S["tab-row"])
        left = self._content()
        self._split(left)
        self._commands()
        self._central_widget()

    def _central_widget(self):
        root = QWidget(objectName="centre")
        whole = QVBoxLayout(root)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.setSpacing(0)
        whole.addWidget(self.views)
        whole.addWidget(self.splitter, 1)
        line = row(
            self.light,
            self.status,
            self.waiting,
            self.place,
            self.zoom,
            self.version,
            margins=(S["gap-group"], 0, S["gap-group"], 0),
        )
        line.setStretch(1, 1)
        status = panel("status", line)
        status.setFixedHeight(S["status-bar"])
        whole.addWidget(status)
        self.setCentralWidget(root)

    def _commands(self):
        self.light = Dot()
        self.status = Elided("Ready")
        self.waiting = button("", self.go_to_waiting)
        self.waiting.setToolTip("Go to the chat that needs you")
        self.waiting.setProperty("state", "warn")
        self.waiting.hide()
        self.place = label(dim=True)
        self.zoom = QToolButton(
            toolTip="Reset zoom (Ctrl+0)", accessibleName="Reset zoom"
        )
        self.zoom.clicked.connect(lambda: self.editor.zoom_by(0))
        self.version = label(f"v{package_version()}", dim=True)
        self.version.setToolTip("The version of Bear Harness")
        self.commands = Commands(self)
        self.setMenuBar(self.commands)
        self.views = Views(self.commands)
        self.views.layout().addWidget(self.plus)
        self.views.layout().addWidget(self.settings)
        self.views.layout().setContentsMargins(S["gap"], 0, S["gap"], 0)

    def _split(self, left):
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

    def _content(self):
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
        self.panes.addWidget(self.help)
        self.panes.addWidget(self.git)
        self.panes.addWidget(self.agents)
        left = QWidget(objectName="centre")
        column = QVBoxLayout(left)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self.tab_row)
        column.addLayout(self.panes, 1)
        self.editor.raise_()  # the last one added starts on top

        return left

    def _connect(self) -> None:
        editor = self.editor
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

        self._connect_browser(self.browser, self.backend)
        self._connect_agents(self.agents, self.assistant.about)
        self._connect_assistant(self.backend)
        cancel = QShortcut(QKeySequence("Escape"), self)
        cancel.activated.connect(self._escape)

    def _connect_agents(self, view, about) -> None:
        view.created.connect(self.new_agent)
        view.api_created.connect(lambda: self.new_api_agent())
        view.outside_created.connect(lambda: self.new_outside_agent())
        view.page_wanted.connect(lambda: self.show_page())
        view.need.attended.connect(self.attend)
        view.table.chosen.connect(self.choose_agent)
        view.table.opened.connect(lambda _key: self.focus_assistant())
        view.table.menu_wanted.connect(self._agent_menu)
        self.connect_settings(about)
        self.tabs.menu_wanted.connect(self._tab_menu)
        self.browser.sender.chosen.connect(self.set_submit)
        self.browser.wanted.connect(self._take_page_back)
        self.backend.tested.connect(self._tested)

    def _connect_browser(self, browser, backend) -> None:
        self.debug.describe_page.connect(backend.describe_page)
        browser.sites.activated.connect(self._site_chosen)
        browser.add.clicked.connect(self.add_site)
        browser.place.activated.connect(self._move_site)
        browser.retry.clicked.connect(self._retry)
        browser.detect.clicked.connect(backend.detect_again)
        browser.outlines.toggled.connect(backend.set_outlines)
        for part, (_, _, pick) in browser.parts.items():
            pick.clicked.connect(lambda _=False, part=part: self._pick(part))

    def _connect_assistant(self, backend) -> None:
        panel_ = self.assistant
        panel_.send.connect(self.send)
        panel_.stop.connect(self.stop)
        panel_.switch.connect(self._undo)
        panel_.ask.naming.connect(backend.list_files)
        panel_.new_chat.connect(self.new_chat)
        panel_.read_again.connect(self._read_again)
        panel_.allow.connect(self._allow)
        panel_.always.connect(self._always)
        panel_.decline.connect(self._decline)
        panel_.use_copied.connect(lambda: self._use_copied(True))
        panel_.copy_again.connect(
            lambda: self._copy(self._chat.conversation.copied)
        )
        clipboard = QGuiApplication.clipboard()
        clipboard.dataChanged.connect(self._clipboard_changed)

        self._connect_backend(backend, panel_)

    def _connect_backend(self, backend, panel_) -> None:
        backend.said.connect(self._said)
        backend.did.connect(self._did)
        backend.failed.connect(self._failed)
        backend.changed.connect(self._files_changed)
        backend.listed.connect(panel_.ask.set_names)
        backend.unsent.connect(self._unsent)
        backend.hinted.connect(self._hinted)
        backend.asked.connect(self._asked)
        backend.answered.connect(self._answered)
        backend.send_wanted.connect(self._press_send)
        backend.copied.connect(self._copy)
        backend.copied_wanted.connect(self._want_copied)
        backend.working.connect(self._working)
        backend.surveyed.connect(self._surveyed)
        backend.site_changed.connect(self._site_found)
        backend.servers.connect(panel_.servers.setText)
