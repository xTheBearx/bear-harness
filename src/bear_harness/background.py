"""Run a one-off dialog or diagnostics task without a nested event loop."""

from __future__ import annotations

from collections.abc import Callable
from threading import Thread

from PySide6.QtCore import QObject, Signal


class Task(QObject):
    """Keep the sender alive only through the worker and dispatch to a bound Qt
    slot.

    Capture immutable inputs before calling start. The worker must never access
    a
    widget. Qt automatically disconnects the slot if its receiver is destroyed.
    """

    finished = Signal(object, str)

    def start(self, work: Callable, receive: Callable) -> None:
        self.finished.connect(receive)

        def run():
            try:
                result = work()
            except Exception as exc:
                self.finished.emit(None, str(exc) or type(exc).__name__)
            else:
                self.finished.emit(result, "")

        Thread(target=run, daemon=True).start()
