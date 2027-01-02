"""A window of its own for the page of one agent.

The page is the same one as on the browser tab. Closing the window puts it back
there, where it keeps working behind what the user looks at.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent
from PySide6.QtWidgets import (
    QFrame,
    QVBoxLayout,
)

from .frames import Framed
from .theme import S, button, elided, label, row


class PageWindow(Framed):
    """Shows the page of an agent until it is closed to the background."""

    def __init__(self, host, page=None, title: str = "") -> None:
        super().__init__(host, title)
        self.host = host
        self.page = None
        self.passing = False  # opened for one press of the send button
        self.holder = QVBoxLayout()
        self.note = QFrame(objectName="note")
        self.words = elided()
        self.note.setLayout(
            row(
                label("⚠"),
                self.words,
                margins=(S["gap-group"], S["gap"], S["gap"], S["gap"]),
            )
        )
        self.note.layout().setStretch(1, 1)
        self.note.hide()
        self._fill()
        self.resize(S["page-fit"], 2 * S["side-panel"])
        if page:
            self.hold(page)

    def _fill(self) -> None:
        self.body.addWidget(self.note)
        self.body.addLayout(self.holder, 1)
        self.state = elided(dim=True)
        away = button("Close to background", self.reject, primary=True)
        away.setToolTip("The page keeps working (Esc)")
        away.setDefault(True)
        self.add_buttons(self.state, away)

    def hold(self, page) -> None:
        """Take a page from its browser tab."""
        self.page = page
        self.host.page_windows[page] = self
        self.host.browser.lend(page)
        self.holder.addWidget(page)
        page.show()
        self.refresh()

    def release(self) -> None:
        """Put the page back on its tab."""
        page, self.page = self.page, None
        if page:
            self.host.page_windows.pop(page, None)
            self.holder.removeWidget(page)
            self.host.browser.take_back(page)
            self.host.page_returned()

    def refresh(self) -> None:
        """Say how the agent stands."""
        if not self.page:
            return
        talk = self.page.conversation
        asks = self.host.pick_words or talk.asks
        self.note.setVisible(bool(asks))
        self.words.setText(asks)
        self.state.setText(talk.state[1])
        if self.passing and "send" not in talk.cards:
            self.reject()

    def reject(self) -> None:
        self.release()
        super().reject()
        self.deleteLater()

    def dismiss(self) -> None:
        """The page goes away, and this window with it."""
        PageWindow.reject(self)

    def closeEvent(self, event) -> None:
        self.reject()
        event.accept()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if (
            event.type() == QEvent.Type.ActivationChange
            and self.isActiveWindow()
            and self.page
        ):
            self.host.use_page(self.page)
