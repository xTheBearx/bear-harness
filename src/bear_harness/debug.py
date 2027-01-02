"""The Debug tab: shows the debug log, for the user to look through and copy."""

from __future__ import annotations

import platform
import subprocess
import sys
from collections.abc import Callable, Iterable
from dataclasses import MISSING, fields
from functools import cache
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as installed
from pathlib import Path

import PySide6
from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWebEngineCore import qWebEngineChromiumVersion
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QCheckBox,
    QPlainTextEdit,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .background import Task
from .record import log
from .sites import Site
from .theme import M, S, button, code_font, label, panel, refresh_state, row
from .ui import clean

TOGETHER = 500  # ms in which notes are shown together


@cache
def package_version() -> str:
    """The installed version, without running Git on the GUI thread."""
    try:
        return installed("bear-harness")
    except PackageNotFoundError:
        return "(not installed)"  # run from a folder with the source


def version() -> str:
    """The version, with the commit if the program runs from a checkout."""
    number = package_version()
    folder = Path(__file__).parents[2]
    if not (folder / ".git").exists():
        return number
    try:
        done = subprocess.run(
            ["git", "log", "-1", "--format=%h of %cs"],
            cwd=folder,
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return number
    return f"{number}, commit {done.stdout.strip()}" if done.stdout else number


def describe_site(site: Site) -> str:
    """The settings of a website that differ from the usual ones."""
    out = []
    for f in fields(Site):
        value = getattr(site, f.name)
        usual = (
            f.default if f.default_factory is MISSING else f.default_factory()
        )
        if f.name == "name" or value == usual:
            continue
        if f.name == "auth_servers":
            value = "(set)"
        elif f.name == "browser":
            value = Path(value).name
        out.append(f"  {f.name} = {value}")
    return log.tidy("\n".join([f"Website {site.name}", *out]))


class _Ear(QObject):
    """Takes word of a note to the window's thread. It outlives the pane, as a
    note can come from any thread at any time."""

    noted = Signal(str)


class DebugPane(QWidget):
    describe_page = (
        Signal()
    )  # the user wants the page in use described in the log

    def __init__(self, sites: Callable[[], Iterable[Site]]) -> None:
        super().__init__(objectName="centre")
        self._sites = sites
        self._version = package_version()
        self._platform = sys.platform
        self._started = False
        self._seen = -1  # how far the log was when it was last shown
        self.words = QCheckBox("Include messages, replies and code")
        self.words.toggled.connect(self.refresh)
        self.copy = button("Copy", self._copy, primary=True)
        self.copy.setToolTip("Copy the full log as shown")
        self._copied = QTimer(self, singleShot=True, interval=M["outcome-ms"])
        self._copied.timeout.connect(self._restore_copy)
        self.describe = button("Describe page now", self.describe_page.emit)
        self.clear = button("Clear", self._clear)
        self.view = QPlainTextEdit(readOnly=True)
        self.view.setAccessibleName("Debug log")
        self.view.setTabChangesFocus(True)
        self.view.setFont(code_font())
        self.view.document().setDocumentMargin(S["gap-group"])
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self._layout()
        self._ear = _Ear()
        self._ear.noted.connect(self._soon)
        self._hear = self._ear.noted.emit
        self._timer = QTimer(self, singleShot=True, interval=TOGETHER)
        self._timer.timeout.connect(self._look)
        self.view.selectionChanged.connect(self._soon)

    def _layout(self) -> None:
        hint = label(
            "This log stays on your computer. Check it before sharing. "
            "It can identify websites and tools you use.",
            dim=True,
        )
        hint.setWordWrap(True)
        words = QVBoxLayout()
        gap = S["gap-group"]
        words.setContentsMargins(gap, 0, gap, 0)
        words.addWidget(hint)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(S["gap"])
        self.commands = row(self.copy, self.describe, self.clear, None)
        self.bar = row(
            self.commands, self.words, margins=(gap, S["gap"], gap, S["gap"])
        )
        strip = panel("strip", self.bar)
        strip.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
        )
        layout.addWidget(strip)
        layout.addLayout(words)
        layout.addWidget(self.view, 1)

    def start(self) -> None:
        if not self._started:
            self._started = True
            Task().start(
                lambda: (version(), platform.platform()), self._identified
            )
        self._listen(True)
        self.refresh()

    def _identified(self, result, error: str) -> None:
        if not error:
            self._version, self._platform = result
        self._seen = -1
        self._soon()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        needed = (
            self.commands.minimumSize().width()
            + self.words.sizeHint().width()
            + S["gap"]
            + 2 * S["gap-group"]
        )
        direction = QBoxLayout.Direction
        self.bar.setDirection(
            direction.TopToBottom
            if self.width() < needed
            else direction.LeftToRight
        )

    def stop(self) -> None:
        self._listen(False)

    def _listen(self, wanted: bool) -> None:
        log.heard = [hear for hear in log.heard if hear is not self._hear]
        if wanted:
            log.heard.append(self._hear)

    def _soon(self, *_args) -> None:
        """Notes that come close together are shown together."""
        if self._hear in log.heard and not self._timer.isActive():
            self._timer.start()

    def text(self) -> str:
        """The log, headed by what is needed to make sense of it."""
        head = [
            f"Bear Harness {self._version}",
            f"{self._platform}, Python {platform.python_version()}, PySide "
            f"{PySide6.__version__}, Chromium "
            f"{qWebEngineChromiumVersion()}, {sys.platform}",
            *(describe_site(s) for s in self._sites()),
        ]
        return clean("\n".join([*head, "", log.text(self.words.isChecked())]))

    def _look(self) -> None:
        # Leave the text alone while the user is selecting some of it.
        if (
            log.changes != self._seen
            and not self.view.textCursor().hasSelection()
        ):
            self.refresh()

    def refresh(self) -> None:
        self._seen = log.changes
        bar = self.view.verticalScrollBar()
        at_end, at = bar.value() == bar.maximum(), bar.value()
        self.view.setPlainText(self.text())
        bar.setValue(bar.maximum() if at_end else at)

    def _copy(self) -> None:
        self.refresh()
        QApplication.clipboard().setText(self.view.toPlainText())
        self.copy.setText("✓ Copied")
        refresh_state(self.copy, "pass")
        self._copied.start()

    def _restore_copy(self) -> None:
        self.copy.setText("Copy")
        refresh_state(self.copy, "")

    def _clear(self) -> None:
        # An explicit Clear must also clear text the user selected. The passive
        # log refresh deliberately preserves a selection.
        log.clear()
        self.refresh()
