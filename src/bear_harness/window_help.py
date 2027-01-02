"""The Help menu: the guide, the diagnostics, updates and the licence."""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices

from .debug import package_version
from .diagnostics import folder
from .frames import Notice
from .theme import S, app_icon
from .update_window import UpdateWindow


class HelpMixin:
    """Help is a tab beside the open files, and closed like one."""

    def show_help(self) -> None:
        if self.help not in self.tabs.pages():
            self.tabs.add(self.help, "Help", lambda _page: self.close_help())
        self.tabs.choose(self.help)
        self.help.start()

    def close_help(self) -> None:
        if self.tabs.page() is self.help:
            rest = (p for p in self.tabs.pages() if p is not self.help)
            self.tabs.choose(self.tabs.latest(rest))
        self.tabs.remove(self.help)

    def open_diagnostics(self) -> None:
        try:
            folder().mkdir(parents=True, exist_ok=True)
        except OSError as e:
            self._say(f"The diagnostics folder cannot be made: {e}", "warn")
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder()))):
            self._say(f"Open this folder yourself: {folder()}", "warn")

    def check_updates(self) -> None:
        window = UpdateWindow(self)
        window.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        window.open()

    def about(self) -> None:
        box = Notice(
            self, "About Bear Harness", f"Bear Harness v{package_version()}"
        )
        box.setIconPixmap(app_icon().pixmap(S["views-bar"], S["views-bar"]))
        box.setInformativeText(
            "A code editor and workplace for AI agents that work together on "
            "your project.\n\n"
            "Free software under the GNU GPL, version 3, without any "
            "warranty.\n\n"
            "Inter and JetBrains Mono NL use the SIL Open Font License."
        )
        box.addButton(box.StandardButton.Close)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.open()
