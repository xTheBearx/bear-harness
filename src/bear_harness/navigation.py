"""Window commands shared by the Code, Browser and Debug views."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QMenuBar,
    QSizePolicy,
    QToolButton,
)

from .agent_commands import AgentCommands
from .menus import icon
from .preferences import MODES, set_theme_mode, theme_mode
from .theme import S, changed, row


class Commands(AgentCommands, QMenuBar):
    """Keep File and view shortcuts active across panes."""

    def __init__(self, window):
        super().__init__(window)
        self.setNativeMenuBar(False)
        self.setFixedHeight(S["menu-bar"])
        self.host = window
        self.commands: dict[str, QAction] = {}
        self._file_and_edit_menus()
        self._view_menu()

        self.current = self.addMenu("&Git")
        self.current.addAction(self.commands["git"])
        self.current.addSeparator()
        window.git.populate_menu(self.current)

        self._agents_menu()
        self._browser_menu()
        self._assistant_menu()
        self._settings_menu()

        self.current = self.addMenu("&Help")
        self.add("help", "Using Bear Harness", "F1", window.help_dialog)
        self.add("about", "About Bear Harness", "", window.about)
        for action in self.actions():
            action.menu().aboutToShow.connect(self.refresh)
            action.menu().setToolTipsVisible(True)
        changed(QApplication.instance()).connect(self.refresh)

    def _file_and_edit_menus(self):
        window = self.host
        bar = window.editor.bar
        # Share editor actions with the context menu and standalone EditorPane.
        bar.menus.hide()
        file, *editing = [item.menu() for item in bar.menus.actions()]
        self.current = self.addMenu("&File")
        self.add(
            "project", "Open project…", "Ctrl+Shift+O", window.browse_project
        )
        self.add("open", "Open file…", "Ctrl+O", self._open)
        self.add("reopen", "Reopen closed file", "Ctrl+Shift+T", self._reopen)
        self.current.addSeparator()
        for action in file.actions():
            if action != bar.actions_["close"]:
                self.current.addAction(action)
        self.add("close", "Close tab", "Ctrl+W", self._close)
        # There is one Ctrl+W dispatcher for files and browser tabs.
        bar.actions_["close"].setShortcut(QKeySequence())
        self.add("quit", "Quit", "Ctrl+Q", window.close)
        self.editing = [self.addMenu(menu) for menu in editing]

    def _view_menu(self):
        window = self.host
        editor = window.editor
        self.current = self.addMenu("&View")
        self.add(
            "back", "Back", "Alt+Left", lambda: window.tabs.navigate(False)
        )
        self.add(
            "forward",
            "Forward",
            "Alt+Right",
            lambda: window.tabs.navigate(True),
        )
        self.current.addSeparator()
        self._view_group(window)
        self.current.addSeparator()
        self._toggle("files", "Project files", "Ctrl+B", self._files)
        self._toggle(
            "assistant", "Assistant", "Ctrl+Shift+B", window.toggle_assistant
        )
        self.current.addSeparator()
        self.add(
            "in", "Zoom in", "Ctrl++", lambda: editor.zoom_by(1)
        ).setShortcuts([QKeySequence("Ctrl++"), QKeySequence("Ctrl+=")])
        self.add("out", "Zoom out", "Ctrl+-", lambda: editor.zoom_by(-1))
        self.add("reset", "Reset zoom", "Ctrl+0", lambda: editor.zoom_by(0))

    def _view_group(self, window):
        self.views = QActionGroup(self)
        for index, (name, text, show) in enumerate(
            (
                ("agents", "Agents", window.show_agents),
                ("code", "Code", window.show_code),
                ("browser", "Browser", window.show_chat),
                ("debug", "Debug log", window.show_debug),
                ("git", "Git", window.show_git),
            ),
            1,
        ):
            self.views.addAction(
                self._toggle(name, text, f"Ctrl+{index}", show)
            )

    def _browser_menu(self):
        window = self.host
        browser = window.browser
        self.current = self.addMenu("&Browser")
        # Each popup has its own menu action and shares only the commands.
        self.new_windows = self.current.addMenu("Add a tab")
        self.new_windows.aboutToShow.connect(self._new_windows)
        self.add("site", "Add website…", "", window.add_site)
        self.add("chat", "New chat", "", window.new_chat)
        self.add("address", "Go to address", "", self._address)
        self.add("page-back", "Previous page", "", browser.back.click)
        self.add("reload", "Reload page", "", browser.reload.click)
        self.add("retry", "Retry card", "", browser.retry.click)
        self.current.addSeparator()
        self.add("detect", "Detect again", "", browser.detect.click)
        self._toggle("outlines", "Outlines", "", browser.outlines.click)
        for key, (_, _, pick) in browser.parts.items():
            self.add(
                "pick-" + key,
                pick.accessibleName(),
                "",
                lambda b=pick: self._pick(b),
            )

    def _assistant_menu(self):
        window = self.host
        assistant = window.assistant
        self.current = self.addMenu("&Assistant")
        self.add(
            "focus", "Write a request", "Ctrl+Shift+L", window.focus_assistant
        )
        self.add("attach", "Send project file with request", "", self._attach)
        self.add("send", "Send request", "", assistant.send_button.click)
        self.add("stop", "Stop", "", assistant.stop_button.click)
        self.current.addSeparator()
        self._log_commands(window)

    def _log_commands(self, window):
        self.add(
            "describe",
            "Describe page now",
            "",
            lambda: self._debug(window.debug.describe),
        )
        self._toggle(
            "words",
            "Include messages, replies and code in log",
            "",
            window.debug.words.click,
        )
        self.add(
            "copy-log",
            "Copy debug log",
            "",
            lambda: self._debug(window.debug.copy),
        )
        self.add(
            "clear-log",
            "Clear debug log",
            "",
            lambda: self._debug(window.debug.clear),
        )

    def _settings_menu(self):
        window = self.host
        self.current = self.addMenu("&Settings")
        self.add("settings", "Settings…", "Ctrl+,", window.open_settings)
        self.current.addSeparator()
        self.themes = QActionGroup(self)
        for mode, text in zip(
            MODES,
            ("Follow system theme", "Light theme", "Dark theme"),
            strict=True,
        ):
            self.themes.addAction(
                self._toggle(mode, text, "", lambda m=mode: set_theme_mode(m))
            )

    def add(
        self,
        key: str,
        title: str,
        keys: str,
        callback: Callable,
    ):
        action = QAction(title, self)
        if keys:
            action.setShortcut(QKeySequence(keys))
        action.triggered.connect(lambda unused=False: callback())
        self.current.addAction(action)
        self.commands[key] = action
        return action

    def _toggle(self, key, title, keys, callback):
        action = self.add(key, title, keys, callback)
        action.setCheckable(True)
        return action

    def _new_windows(self):
        self.host._list_kinds()
        self.new_windows.clear()
        self.new_windows.addActions(self.host.kinds.actions())

    def _address(self):
        self.host.show_chat()
        self.host.browser.address.setFocus()
        self.host.browser.address.selectAll()

    def _open(self):
        self.host.show_code()
        self.host.editor.open_file()

    def _reopen(self):
        self.host.show_code()
        self.host.editor.reopen()

    def _pick(self, button):
        self.host.show_chat()
        button.click()

    def _debug(self, button):
        self.host.show_debug()
        button.click()

    def _files(self):
        self.host.show_code()
        self.host.editor.toggle_files()
        self.refresh()

    def _attach(self):
        self.host.editor.attach_selected()
        self.host.focus_assistant()

    def _close(self):
        w = self.host
        if w.panes.currentWidget() is w.editor:
            w.editor.close_page()
        elif w.panes.currentWidget() is w.debug:
            w._close_debug(w.debug)
        elif w.panes.currentWidget() is w.browser:
            w.close_chat(w.tabs.page())

    def refresh(self):
        w, actions = self.host, self.commands
        pane = w.panes.currentWidget()
        code = pane is w.editor
        w.editor.bar.menus.setEnabled(code)
        w.editor.bar.refresh()
        self._checked_views(pane, code)
        actions["project"].setEnabled(not w.agents_busy)
        actions["open"].setEnabled(w.project is not None)
        actions["reopen"].setEnabled(bool(w.editor.closed_files))
        actions["close"].setEnabled(
            w.editor.can_close()
            if code
            else pane is w.debug or (pane is w.browser and not w._busy)
        )
        actions["settings"].setEnabled(not w.agents_busy and w.site is not None)
        actions["attach"].setEnabled(
            code and w.editor.tree.currentIndex().isValid()
        )
        actions["send"].setEnabled(w.assistant.send_button.isEnabled())
        actions["stop"].setEnabled(w.assistant.stop_button.isEnabled())
        self._browser_state(w, actions)
        for key in ("in", "out", "reset"):
            actions[key].setEnabled(code)
        for forward, key in ((False, "back"), (True, "forward")):
            actions[key].setEnabled(w.tabs.destination(forward) is not None)

    def _browser_state(self, w, actions):
        self._agent_state(w, actions)
        actions["site"].setEnabled(True)
        actions["chat"].setEnabled(
            w.assistant.reset.isEnabled() and w.site is not None
        )
        actions["retry"].setText(w.browser.retry.text())
        actions["retry"].setEnabled(
            w.browser.retry.isEnabled() and not w.browser.retry.isHidden()
        )
        for key in ("address", "page-back", "reload"):
            actions[key].setEnabled(w.browser.web is not None)
        for key in ("detect", "outlines"):
            actions[key].setEnabled(not w.browser.strip.isHidden())
        for key, (_, _, pick) in w.browser.parts.items():
            actions["pick-" + key].setEnabled(
                not w.browser.strip.isHidden() and pick.isEnabled()
            )

    def _checked_views(self, pane, code):
        w, actions = self.host, self.commands
        for action in self.editing:
            action.setEnabled(code)
        for name, page in (
            ("agents", w.agents),
            ("code", w.editor),
            ("browser", w.browser),
            ("debug", w.debug),
            ("git", w.git),
        ):
            actions[name].setChecked(page is pane)
        actions[theme_mode()].setChecked(True)
        actions["files"].setChecked(w.editor.files_visible())
        actions["assistant"].setChecked(not w.assistant.isHidden())
        actions["words"].setChecked(w.debug.words.isChecked())
        actions["outlines"].setChecked(w.browser.outlines.isChecked())


class Views(QFrame):
    """Persistent view choices and history for the pages in each view."""

    def __init__(self, commands: Commands):
        super().__init__(objectName="views")
        self.setFixedHeight(S["views-bar"])
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.buttons = {}
        views = ("agents", "code", "browser", "debug", "git")
        for key in ("back", "forward", *views):
            action = commands.commands[key]
            tool = QToolButton()
            tool.setDefaultAction(action)
            tool.setToolTip(f"{action.text()} ({action.shortcut().toString()})")
            tool.setAccessibleName(action.text())
            tool.setIconSize(QSize(S["icon-view"], S["icon-view"]))
            tool.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            tool.setFixedHeight(S["views-bar"] - S["line"])
            self.buttons[key] = tool
        self.setLayout(
            row(*self.buttons.values(), None, spacing=S["gap-tight"])
        )
        self._icons()
        changed(QApplication.instance()).connect(self._icons)
        commands.views.triggered.connect(self._icons)

    def _icons(self):
        for key, button in self.buttons.items():
            muted = button.isCheckable() and not button.isChecked()
            button.setIcon(icon(key, color_key="muted" if muted else "text"))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        wide = event.size().width() >= S["page-fit"] - S["side-panel"]
        style = (
            Qt.ToolButtonStyle.ToolButtonTextBesideIcon
            if wide
            else Qt.ToolButtonStyle.ToolButtonIconOnly
        )
        for button in self.buttons.values():
            if button.isCheckable():
                button.setToolButtonStyle(style)
