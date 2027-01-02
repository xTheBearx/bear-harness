"""Tab selection, view commands and project navigation."""

from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtWidgets import QApplication, QFileDialog, QWidget

from .frames import FileList
from .record import log
from .sites import site_names
from .theme import explain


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

    def _escape(self) -> None:
        if self._picking:
            self.backend.cancel_pick()
        elif self.git.active and self.git.filter.hasFocus():
            self.git.filter.clear()
        elif self.tabs.page() is self.help:
            self.help.clear_search() or self.close_help()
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
        pages = [current] if special else self._beside(current)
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

    def _beside(self, current) -> list:
        """The tabs of a view. Help stands beside the open files."""
        if current is self.browser:
            return current.pages()
        there = self.help in self.tabs.pages()
        return [*self.editor.pages(), *[self.help] * there]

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
        code = self.panes.currentWidget() is self.editor
        self.zoom.setVisible(code and bool(self.editor.view()))
        self.zoom.setText(f"{self.editor.zoom_percent} %")
        place = self._place_in_git() if self.git.active else ""
        if code and (editor := self.editor.current()):
            place = self._place_in_file(editor)
        self.place.setText(place)
        self.place.setVisible(bool(place))

    def _place_in_git(self) -> str:
        status = self.git.status
        if not status.get("upstream"):
            return "Git"
        return f"{status['ahead']} ahead  ·  {status['behind']} behind"

    @staticmethod
    def _place_in_file(editor) -> str:
        cursor = editor.textCursor()
        ending = "CRLF" if editor.newline == "\r\n" else "LF"
        return (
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
        explain(projects, html.escape(str(self.project or "")))

    def browse_project(self) -> None:
        start = str(self.project or Path.home())
        dialog = FileList(self, "Open project", start)
        dialog.setFileMode(QFileDialog.FileMode.Directory)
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
        self.schedules.open(text)
        self._fill_projects()
        self._check()
