"""The one frame that Bear Design gives every window the program draws.

A window of the program's own is a ``Framed``. Those that Qt puts together, like
questions and file lists, get the same title bar once they are complete.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QSizeGrip,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .theme import S, close_button, elided, row

TAB = Qt.FocusPolicy.TabFocus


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
        self.bar = TitleBar(self)
        whole.addWidget(self.bar)
        whole.addLayout(self.body, 1)

    def setVisible(self, visible: bool) -> None:
        if visible and not self.focusWidget():
            # Qt would start with the first control there is, which is the ×.
            part = self.bar.close_.nextInFocusChain()
            while part is not self.bar.close_:
                if part.focusPolicy() & TAB and part.isEnabledTo(self):
                    part.setFocus()
                    break
                part = part.nextInFocusChain()
        super().setVisible(visible)

    def lines(self, gap: str = "gap") -> QVBoxLayout:
        """The space for what the window holds, above its buttons."""
        column = QVBoxLayout()
        column.setContentsMargins(*([S["dialog-margin"]] * 4))
        column.setSpacing(S[gap])
        self.body.addLayout(column, 1)
        return column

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


def _mark(widget: QWidget, name: str) -> None:
    """The style sheet looks at marks only once by itself."""
    widget.setProperty(name, True)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def dress(dialog: QDialog) -> None:
    """Put the title bar over what is in a window already."""
    _mark(dialog, "framed")
    dialog.setContentsMargins(*([S["mark-line"]] * 4))
    bar = TitleBar(dialog)
    dialog.layout().setMenuBar(bar)
    bar.show()


class Dressed:
    """For windows that Qt fills. Qt may lay them out anew with each text, so
    they get their frame when they are shown."""

    _dressed = False

    def frameless(self) -> None:
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)

    def showEvent(self, event) -> None:
        if not self._dressed:
            self._dressed = True
            size = self.size()
            dress(self)
            size.setHeight(size.height() + S["dialog-title"])
            self.resize(size)
        super().showEvent(event)


class Notice(Dressed, QMessageBox):
    """A question, or something to know. Its text is never taken as markup."""

    def __init__(self, parent, title: str, text: str = "") -> None:
        super().__init__(parent)
        self.frameless()
        self.setWindowTitle(title)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setText(text)
        self.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )

    def showEvent(self, event) -> None:
        main = self.defaultButton()
        if main and self.buttonRole(main) == self.ButtonRole.AcceptRole:
            _mark(main, "primary")
        self._widen()
        super().showEvent(event)

    def _widen(self) -> None:
        """Qt keeps room for a sign at the left and makes the text narrow."""
        grid = self.layout()
        if self.iconPixmap().isNull():
            grid.setHorizontalSpacing(0)
            for index in range(grid.count()):
                if space := grid.itemAt(index).spacerItem():
                    space.changeSize(0, 0)
        for words in self.findChildren(QLabel):
            if words.objectName().endswith("label") and words.text():
                words.setMinimumWidth(S["side-panel-media"])


class FileList(Dressed, QFileDialog):
    """Files and folders to choose from. It is drawn by the program, as the
    window of the system would hold up everything else."""

    def __init__(self, parent, title: str, *where: str) -> None:
        super().__init__(parent, title, *where)
        self.frameless()
        self.setOption(self.Option.DontUseNativeDialog)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)


class Prompt(Dressed, QInputDialog):
    """Asks for one thing. ``answer`` is None if the user cancels."""

    def __init__(self, parent, title: str, text: str, act: str) -> None:
        """``act`` is what its first button says it does."""
        super().__init__(parent)
        self.frameless()
        self.setWindowTitle(title)
        self.setLabelText(text)
        self._act = act

    def showEvent(self, event) -> None:
        for box in self.findChildren(QDialogButtonBox):
            _mark(box.button(box.StandardButton.Ok), "primary")
        super().showEvent(event)
        for number in self.findChildren(QSpinBox):
            number.selectAll()  # typing replaces it

    def _asked(self) -> int:
        # Only now it is known what is asked, which its button depends on.
        self.setOkButtonText(self._act)
        return self.exec()

    def text(self, *, hidden: bool = False) -> str | None:
        if hidden:
            self.setTextEchoMode(QLineEdit.EchoMode.Password)
        return self.textValue() if self._asked() else None

    def number(self, now: int, least: int, most: int) -> int | None:
        self.setInputMode(self.InputMode.IntInput)
        self.setIntRange(least, most)
        self.setIntValue(now)
        return self.intValue() if self._asked() else None

    def choice(self, names: list[str]) -> str | None:
        self.setComboBoxItems(names)
        return self.textValue() if self._asked() else None
