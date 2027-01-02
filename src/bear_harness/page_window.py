"""A window of its own for the page of one agent.

The page is the same one as on the browser tab. Closing the window puts it back
there, where it keeps working behind what the user looks at.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QLabel,
    QSizeGrip,
    QVBoxLayout,
)

from .theme import S, button, close_button, elided, label, row


class TitleBar(QFrame):
    """The title and the × of a window without a frame from the system."""

    def __init__(self, window: QDialog) -> None:
        super().__init__(objectName="dialogTitle")
        self.setFixedHeight(S["dialog-title"])
        self.words = elided(window.windowTitle())
        self.words.setObjectName("dialogName")
        window.windowTitleChanged.connect(self.words.setText)
        self.close_ = close_button(window.reject, "Close (Esc)")
        self.setLayout(
            row(
                self.words,
                self.close_,
                margins=(S["dialog-margin"], 0, S["gap"], 0),
            )
        )

    def mousePressEvent(self, event) -> None:
        handle = self.window().windowHandle()
        if event.button() == Qt.MouseButton.LeftButton and handle:
            handle.startSystemMove()
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, _event) -> None:
        window = self.window()
        window.showNormal() if window.isMaximized() else window.showMaximized()


class Framed(QDialog):
    """A window with the frame that Bear Design gives every dialog."""

    def __init__(self, parent, title: str) -> None:
        super().__init__(parent, Qt.WindowType.FramelessWindowHint)
        self.setObjectName("framed")
        self.setWindowTitle(title)
        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(0)
        whole = QVBoxLayout(self)
        whole.setContentsMargins(*([S["mark-line"]] * 4))
        whole.setSpacing(0)
        whole.addWidget(TitleBar(self))
        whole.addLayout(self.body, 1)

    def fit_height(self) -> None:
        """Make room for what is shown now."""
        whole = self.layout()
        whole.activate()
        # The form gives some rows the height of their narrower size, so the
        # others need that room as well.
        wanted = max(
            whole.totalHeightForWidth(self.width()),
            whole.totalSizeHint().height(),
        )
        if wanted > self.height():
            self.resize(self.width(), wanted)

    def fit_words(self) -> None:
        """Just enough room for all its words, without space left over. It
        never takes away what the user gave it."""
        whole = self.layout()
        whole.activate()
        wanted = whole.totalHeightForWidth(self.width())
        self.resize(self.width(), max(wanted, self.height()))
        whole.activate()
        # A row of a form can still be lower than the words in it need.
        short = sum(
            max(words.heightForWidth(words.width()) - words.height(), 0)
            for words in self.findChildren(QLabel)
            if words.wordWrap() and words.isVisible()
        )
        self.resize(self.width(), self.height() + short)

    def add_buttons(self, *items) -> None:
        """The row at the bottom, with a corner to drag the size by."""
        margin = S["dialog-margin"]
        line = row(*items, QSizeGrip(self), margins=(margin, S["gap"], 0, 0))
        line.setAlignment(
            line.itemAt(line.count() - 1).widget(),
            Qt.AlignmentFlag.AlignBottom,
        )
        line.setContentsMargins(margin, S["gap"], S["gap-tight"], S["gap"])
        line.setStretch(0, 1)
        bar = QFrame(objectName="dialogButtons")
        bar.setLayout(line)
        self.body.addWidget(bar)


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
