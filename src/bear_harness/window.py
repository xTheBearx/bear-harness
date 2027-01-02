"""Main window lifetime, keyboard focus and approval of unsaved edits."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox

from .agents_view import AgentsPane
from .assistant import AssistantPanel
from .backend import Approval, Backend
from .browser_pane import DRIVERS as DRIVERS
from .browser_pane import ELSEWHERE as ELSEWHERE
from .browser_pane import LATER as LATER
from .browser_pane import STATES as STATES
from .browser_pane import AwayTab as AwayTab
from .browser_pane import BrowserPane as BrowserPane
from .browser_pane import PageBar as PageBar
from .debug import DebugPane
from .editor import EditorPane, FileEditor
from .frames import Notice
from .git_view import GitPane
from .help_view import HelpView
from .preferences import settings
from .sites import Site
from .tabs import Tabs
from .theme import app_icon
from .webview import WebTab
from .window_agents import AgentsMixin
from .window_api import ApiMixin
from .window_chats import ChatsMixin
from .window_copies import CopiesMixin
from .window_help import HelpMixin
from .window_layout import WindowLayoutMixin
from .window_leads import LeadsMixin
from .window_mail import MailMixin
from .window_memory import MemoryMixin
from .window_outside import OutsideMixin
from .window_pick import PickMixin
from .window_schedules import SchedulesMixin
from .window_settings import SettingsMixin
from .window_setup import SetupMixin
from .window_sites import SiteTabsMixin
from .window_sites import setup_problem as setup_problem
from .window_tabs import WorkspaceMixin
from .window_team import TeamMixin
from .window_turn import TurnMixin


class MainWindow(
    WindowLayoutMixin,
    WorkspaceMixin,
    SiteTabsMixin,
    AgentsMixin,
    ApiMixin,
    OutsideMixin,
    MailMixin,
    LeadsMixin,
    TeamMixin,
    CopiesMixin,
    SchedulesMixin,
    MemoryMixin,
    PickMixin,
    SetupMixin,
    SettingsMixin,
    HelpMixin,
    ChatsMixin,
    TurnMixin,
    QMainWindow,
):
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
        self._replacements: dict[Path, tuple[FileEditor, int]] = {}

        self.backend = Backend()
        self.tabs = Tabs()
        self.editor = EditorPane(self.tabs)
        self.browser = BrowserPane(self.tabs)
        self.debug = DebugPane(self.known.values)
        self.help = HelpView()
        self.assistant = AssistantPanel()
        self.git = GitPane(self)
        self.agents = AgentsPane()
        self._normal_assistant = True
        self._start(project)

    def _start(self, project: Path | None) -> None:
        self._load_team()
        self._start_mail()
        self._build()
        self._connect()
        self._restore(project)

    def _restore(self, project: Path | None) -> None:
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
        for problem in self._start_problems:
            self.assistant.add_problem(problem, False)
        self._update_tabs()
        self._show_place()
        if self.saved.value("agents/open", False, type=bool):
            self.show_agents()
        elif not self.assistant.isHidden():
            self.assistant.ask.setFocus()

    @property
    def site(self) -> Site | None:
        """The website of the chat in use."""
        return self.known.get(self._chat.site_name) if self._chat else None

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
        covered = self._covered_panes()
        widget = focus
        while True:
            widget = (
                widget.nextInFocusChain()
                if forward
                else widget.previousInFocusChain()
            )
            if widget is focus:
                return False
            if self._can_focus(widget, covered):
                reason = Qt.FocusReason
                widget.setFocus(
                    reason.TabFocusReason
                    if forward
                    else reason.BacktabFocusReason
                )
                return True

    def _can_focus(self, widget, covered) -> bool:
        return (
            widget.focusPolicy() & Qt.FocusPolicy.TabFocus
            and widget.isVisible()
            and widget.isEnabled()
            and widget.window() is self
            and not any(
                pane is widget or pane.isAncestorOf(widget) for pane in covered
            )
        )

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
        if not self._discard_edits(editor):
            return False
        # Remember the approved revision in case the user types again.
        self._replacements[editor.path] = (editor, editor.document().revision())
        return True

    def _discard_edits(self, editor: FileEditor) -> bool:
        box = Notice(
            self,
            "Unsaved changes",
            f"You have unsaved changes in {editor.path.name}.",
        )
        box.setInformativeText("Allowing this change discards them.")
        discard = box.addButton(
            "Discard mine and allow", QMessageBox.ButtonRole.DestructiveRole
        )
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is discard

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            QTimer.singleShot(0, self, self._keep_awake)
        if (
            event.type() == QEvent.Type.ActivationChange
            and self.isActiveWindow()
            and hasattr(self, "editor")
            and not self._closing
        ):
            self.editor.refresh_files_async()

    def _keep_awake(self) -> None:
        if self.isMinimized() and not self._closing:
            self.browser.keep_awake(self._busy_pages())

    def _close_others(self) -> None:
        self.schedules.stop()
        for window in list(self.page_windows.values()):
            window.dismiss()

    def closeEvent(self, event) -> None:
        if not self.git.may_leave_project() or not self.editor.settle_unsaved(
            "Bear Harness is about to close."
        ):
            event.ignore()
            return
        self._close_others()
        self._closing = True
        self.git.shutdown()
        self.debug.stop()
        self.editor.finish_recovery()
        self.editor.cancel_opens()
        self.saved.setValue(
            "assistant",
            self._normal_assistant
            if self.git.active
            else not self.assistant.isHidden(),
        )
        self.saved.setValue("agents/open", self.tabs.page() is self.agents)
        self.saved.setValue("splitter", self.splitter.saveState())
        self.saved.setValue("geometry", self.saveGeometry())
        self.saved.sync()
        self.backend.close()
        self.tabs.blockSignals(True)
        self.browser.close_popups()
        for page in self.browser.pages():
            self.browser.remove(page)
        self.browser.profiles.dispose()
        event.accept()

    def _covered_panes(self):
        current = self.panes.currentWidget()
        return [
            w
            for w in (
                self.agents,
                self.editor,
                self.browser,
                self.debug,
                self.help,
                self.git,
            )
            if w is not current
        ] + [p for p in self.browser.pages() if p is not self.browser.chat]
