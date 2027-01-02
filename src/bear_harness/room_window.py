"""The window with what the user sets for the room of one lead."""

from __future__ import annotations

from PySide6.QtWidgets import QCheckBox, QPlainTextEdit

from .frames import Framed
from .letters import LONGEST_NOTE
from .room_store import Room
from .theme import S, allow, button, label, refresh_state, wrapped

HELP = (
    "Every agent in this room is told this, also one that joins later, and "
    "again when a conversation grows long. Use it for rules that always count."
)


class RoomWindow(Framed):
    """``host`` is the main window. It saves what was set."""

    def __init__(self, host, room: Room) -> None:
        super().__init__(host, f"Room of {room.lead}")
        self.host, self.lead = host, room.lead
        self.note = QPlainTextEdit(objectName="detail")
        self.note.setPlainText(room.note)
        self.note.setAccessibleName("Pinned note")
        self.note.setTabChangesFocus(True)
        self.note.textChanged.connect(self._check)
        self.tells = QCheckBox(
            f"Tell {room.lead} when an agent is free and no task is left"
        )
        self.tells.setToolTip(
            f"This starts a turn of {room.lead}, which can cost money"
        )
        self.tells.setChecked(room.tells)
        self.problem = wrapped(dim=False)
        refresh_state(self.problem, "warn")
        name = label("Pinned note")
        name.setBuddy(self.note)
        lines = self.lines()
        lines.addWidget(name)
        lines.addWidget(self.note, 1)
        lines.addWidget(wrapped(HELP))
        lines.addWidget(self.tells)
        self.ok = button("OK", self._accept, primary=True)
        self.ok.setDefault(True)
        self.add_buttons(self.problem, self.ok, button("Cancel", self.reject))
        self.resize(S["page-fit"] // 2, S["side-panel"])
        self.note.setFocus()

    def _words(self) -> str:
        return self.note.toPlainText().strip()

    def _check(self) -> None:
        size, problem = len(self._words()), ""
        if size > LONGEST_NOTE:
            problem = f"That is {size} characters. Use at most {LONGEST_NOTE}."
        self.problem.setText(problem)
        allow(self.ok, not problem, problem)

    def _accept(self) -> None:
        self.host.set_room(
            Room(self.lead, self._words(), self.tells.isChecked())
        )
        self.accept()
