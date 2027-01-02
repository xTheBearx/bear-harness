"""Choose which files that Git ignores go into the copies of a project."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .copy_desk import Ignored
from .copy_files import shown_size
from .frames import Framed
from .theme import S, allow, button, elided, label, wrapped
from .tool_search import is_secret

HELP = (
    "Git ignores these files, so a copy of the project does not have them. "
    "Tick what the agents need for their work, such as installed packages. It "
    "goes into every copy of this project, and into those made later. What a "
    "copy has already stays as it is."
)
SECRET = "may hold secrets"


class IgnoredWindow(Framed):
    """``choose`` gets the names that are ticked."""

    def __init__(self, parent, found: list[Ignored], choose) -> None:
        super().__init__(parent, "Ignored files")
        self.choose = choose
        self.checks: dict[str, QCheckBox] = {}
        boxes = QWidget(objectName="log")
        column = QVBoxLayout(boxes)
        column.setContentsMargins(*([S["gap"]] * 4))
        column.setSpacing(S["gap"])
        for one in found:
            column.addWidget(self._check(one))
        if not found:
            column.addWidget(label("Git ignores no files here.", dim=True))
        column.addStretch(1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(boxes)
        inner = QWidget()
        lines = QVBoxLayout(inner)
        lines.setContentsMargins(*([S["dialog-margin"]] * 4))
        lines.setSpacing(S["gap"])
        lines.addWidget(wrapped(HELP))
        lines.addWidget(area, 1)
        self.body.addWidget(inner, 1)
        self.use = button("Put into the copies", self._use, primary=True)
        allow(self.use, bool(found), "Git ignores no files here.")
        self.add_buttons(elided(), self.use, button("Cancel", self.reject))
        next(iter(self.checks.values()), self.use).setFocus()
        self.resize(S["page-fit"] // 2, S["side-panel"] + S["card-min"])

    def _check(self, one: Ignored) -> QCheckBox:
        secret = is_secret(Path(one.name))
        more = f", {SECRET}" if secret else ""
        check = QCheckBox(f"{one.name}  ({shown_size(one.size)}{more})")
        check.setChecked(one.chosen)
        self.checks[one.name] = check
        return check

    def _use(self) -> None:
        names = [n for n, check in self.checks.items() if check.isChecked()]
        self.choose(names)
        self.accept()

    def done(self, result: int) -> None:
        super().done(result)
        self.deleteLater()
