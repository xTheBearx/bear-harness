"""Help → Check for updates…"""

from __future__ import annotations

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices

from .background import Task
from .frames import Framed
from .outside_setup import CommandLine
from .theme import S, button, refresh_state, wrapped
from .updates import RELEASES, Update, look
from .work_button import WorkButton


class UpdateWindow(Framed):
    """Looks once when it opens. Closing it stops waiting for the answer."""

    def __init__(self, parent, work=look) -> None:
        super().__init__(parent, "Check for updates")
        self.work = work
        self.words = wrapped(
            "Bear Harness asks GitHub for its newest release.", dim=False
        )
        self.words.setAccessibleName("Result")
        self.command = CommandLine()
        lines = self.lines("gap-group")
        lines.addWidget(self.words)
        lines.addWidget(self.command)
        lines.addStretch(1)
        self.page = button("Open download page", self._open, primary=True)
        self.again = WorkButton("Check again", self.look, "Looking…")
        close = button("Close", self.reject)
        self.add_buttons(None, self.page, self.again, close)
        close.setFocus()
        self.resize(S["page-fit"] // 2, self.sizeHint().height())
        self.look()

    def look(self) -> None:
        self.again.start()
        self.page.hide()
        self.command.show_command("")
        Task().start(self.work, self._found)

    def _found(self, update: Update | None, error: str) -> None:
        self.again.end(not error)
        self.words.setText(f"✕ {error}" if error else update.text)
        refresh_state(self.words, "fail" if error else "")
        self.page.setVisible(bool(update and update.newer))
        self.command.show_command(update.command if update else "")
        self.fit_words()

    def _open(self) -> None:
        QDesktopServices.openUrl(QUrl(RELEASES))
