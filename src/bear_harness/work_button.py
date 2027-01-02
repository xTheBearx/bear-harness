"""A button that shows the work it started, and then how that ended."""

from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget

from .theme import button, refresh_state, row
from .theme_style import M, calm

TURNING = "◐◓◑◒"


class WorkButton(QHBoxLayout):
    """``press`` is the button. It keeps one width, whatever it says."""

    def __init__(
        self, text: str, on_click, busy: str = "", *, primary: bool = False
    ) -> None:
        super().__init__()
        self.text, self.busy = text, busy
        self.press: QPushButton = button(text, on_click, primary=primary)
        self.addWidget(self.press)
        self._frame = 0
        self._works = False
        self._turn = QTimer(self.press, interval=M["spinner-frame-ms"])
        self._turn.timeout.connect(self._next)
        self._over = QTimer(
            self.press, singleShot=True, interval=M["outcome-ms"]
        )
        self._over.timeout.connect(self.rest)
        self.keep_width(text, f"{TURNING[0]} {busy}", "✓ Copied", "✕ Failed")

    def keep_width(self, *texts: str) -> None:
        """Room for the longest of these, so nothing beside it moves."""
        self.press.ensurePolished()
        now = self.press.text()
        widths = []
        for text in texts:
            self.press.setText(text)
            widths.append(self.press.sizeHint().width())
        self.press.setText(now)
        self.press.setMinimumWidth(max(widths))

    def beside(self, field: QWidget) -> QHBoxLayout:
        """A row of a field and this button, both of one height."""
        field.ensurePolished()
        self.press.setFixedHeight(field.sizeHint().height())
        return row(field, self)

    def show(self, works: bool, text: str) -> None:
        """For work whose end shows elsewhere: turn, or say these words."""
        self.text = text
        if works and not self._works:
            self.start()
        elif not works:
            self.rest()

    def start(self, busy: str = "") -> None:
        self.busy = busy or self.busy
        self._over.stop()
        self._works = True
        self._frame = -1
        self._next()
        self.press.setEnabled(False)
        refresh_state(self.press, "busy")
        if not calm():
            self._turn.start()

    def _next(self) -> None:
        self._frame += 1
        sign = TURNING[self._frame % len(TURNING)]
        self.press.setText(f"{sign} {self.busy}")

    def end(
        self, ok: bool, done: str = "✓ Done", failed: str = "✕ Failed"
    ) -> None:
        """Say how it ended, for a moment."""
        self.rest()
        self.press.setText(done if ok else failed)
        refresh_state(self.press, "pass" if ok else "fail")
        self._over.start()

    def rest(self) -> None:
        """Its own words again. Cancelled work shows nothing else."""
        self._turn.stop()
        self._over.stop()
        self._works = False
        self.press.setEnabled(True)
        self.press.setText(self.text)
        refresh_state(self.press, "")
