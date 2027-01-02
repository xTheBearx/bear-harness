"""Tab selection, view commands and project navigation."""

from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QWidget

from .debug import package_version
from .record import log
from .sites import site_names
from .theme import S, app_icon


class WorkspaceMixin:
    """Manage the visible pane and active project."""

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
            "Free software under the GNU GPL, version 3, without any "
            "warranty.\n\n"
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
            "Use Ctrl+1 for Agents, Ctrl+2 for Code, Ctrl+3 for Browser, "
            "Ctrl+4 for the debug log and Ctrl+5 for Git. "
            "Press Ctrl+O to open a file in your project.\n\n"
            "Choose a website in Browser, or press New website agent… in "
            "Agents. Use Ctrl+Shift+L to write a request. "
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

    def _escape(self) -> None:
        if self._picking:
            self.backend.cancel_pick()
        elif self.git.active and self.git.filter.hasFocus():
            self.git.filter.clear()
        elif self.tabs.page() is self.agents:
            self.agents.clear_filter()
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
        special = current in (self.agents, self.debug, self.git)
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
            self.kinds.addAction(
                f"Browser window: {name}",
                lambda name=name: self.add_browser(name),
            )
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
        if self.agents_busy or not folder.is_dir():
            self._say(
                "Wait for the assistant."
                if self.agents_busy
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
