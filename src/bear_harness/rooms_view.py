"""A room for each lead: its agents, their tasks and all that they write."""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .conversation import AskBox, Conversation
from .mail_store import BY_USER, TIMED, Message
from .message_card import MessageCard
from .room_store import Room
from .room_tasks import TasksPane
from .task_files import all_clashes
from .task_store import Task
from .theme import Combo, S, button, elided, label, row

MOST = 200  # of the latest messages that a room shows
ALL = "All in the room"
NO_ROOM = (
    "A room opens by itself for each lead. Drag one agent onto another in the "
    "list of agents, and the two have one."
)


def in_room(m: Message, people: set[str]) -> bool:
    """Whether a message is between people of a room. Requests to the lead
    are under Decisions."""
    if m.kind == "request" or (not m.sender and m.kind not in BY_USER):
        return False
    return m.sender in {*people, ""} and m.receiver in {*people, ""}


def together(mail: list[Message]) -> dict[int, list[Message]]:
    """What was written to several at once is one entry."""
    found: dict[int, list[Message]] = {}
    for m in mail:
        several = m.kind not in ("answer", "notice", "handover", TIMED)
        found.setdefault((m.about if several else 0) or m.id, []).append(m)
    return found


class RoomsPane(QWidget):
    written = Signal(object, str)  # names, and a text of the user
    added = Signal(str, str)  # a lead, and a task for its list
    started = Signal(str)  # a lead
    opened = Signal(str)  # a lead, to set what counts for its room

    def __init__(self) -> None:
        super().__init__()
        self.people: dict[str, list[str]] = {}  # lead -> those under it
        self.mail: dict[int, Message] = {}
        self.tasks: list[Task] = []
        self.talks: dict[str, Conversation] = {}
        self.rooms: dict[str, Room] = {}  # what the user set for them
        self.which, self.to = Combo(), Combo()
        self.which.setAccessibleName("Room")
        self.which.currentIndexChanged.connect(self._show)
        self.to.setAccessibleName("Write to")
        self._make_head()
        self.list = TasksPane()
        self.list.added.connect(lambda text: self.added.emit(self.lead, text))
        self.list.started.connect(lambda: self.started.emit(self.lead))
        self.views = QStackedWidget()
        self.words = AskBox(
            objectName="ask", placeholderText="Write to the room"
        )
        self.words.setAccessibleName("Write to the room")
        self.words.setFixedHeight(2 * S["list-row"] + S["gap"])
        self.words.submitted.connect(self._send)
        self.send = button("Send", self._send)
        self.none = label(NO_ROOM, dim=True)
        self.none.setWordWrap(True)
        self.none.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lay_out()
        self.show_people({})

    def _make_head(self) -> None:
        self.who, self.pinned = elided(dim=True), elided()
        self.pinned.hide()
        self.set = button("Room settings…", self._open_room)
        self.set.setToolTip(
            "Pin a note for all in this room, and choose what its lead is told"
        )

    @property
    def lead(self) -> str:
        return self.which.currentData() or ""

    def _lay_out(self) -> None:
        self.room = QWidget()
        lines = QVBoxLayout(self.room)
        lines.setContentsMargins(0, 0, 0, 0)
        lines.setSpacing(S["gap"])
        top = row(label("Room"), self.which, self.who, self.set)
        top.setStretch(2, 1)
        lines.addLayout(top)
        lines.addWidget(self.pinned)
        said = QWidget()
        below = QVBoxLayout(said)
        below.setContentsMargins(0, S["gap"], 0, 0)
        below.setSpacing(S["gap"])
        below.addWidget(self.views, 1)
        foot = row(self.to, self.words, self.send)
        foot.setStretch(1, 1)
        below.addLayout(foot)
        self.split = QSplitter(Qt.Orientation.Vertical)
        self.split.setChildrenCollapsible(False)
        self.split.addWidget(self.list)
        self.split.addWidget(said)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([S["side-panel"] * 2 // 3, S["page-fit"]])
        lines.addWidget(self.split, 1)
        whole = QVBoxLayout(self)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.addWidget(self.room, 1)
        whole.addWidget(self.none)

    # --- what there is --------------------------------------------------------

    def show_people(self, people: dict[str, list[str]]) -> None:
        """The leads, each with the agents under it."""
        if people == self.people and self.which.count():
            return
        now, self.people = self.lead, people
        blocker = QSignalBlocker(self.which)
        self.which.clear()
        for lead in people:
            self.which.addItem(lead, lead)
        self.which.setCurrentIndex(max(self.which.findData(now), 0))
        blocker.unblock()
        self.room.setVisible(bool(people))
        self.none.setVisible(not people)
        for lead in [n for n in self.talks if n not in people]:
            self._drop(lead)
        self._show()

    def show_mail(self, mail: dict[int, Message]) -> None:
        if not self.mail.keys() <= mail.keys():
            for lead in list(self.talks):
                self._drop(lead)  # another project, or something was removed
        self.mail = dict(mail)
        self._show_mail()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._show_mail()

    def show_tasks(self, tasks: list[Task]) -> None:
        self.tasks = tasks
        mine = [t for t in tasks if t.lead == self.lead]
        self.list.show_tasks(mine, all_clashes(tasks))

    def show_rooms(self, rooms: dict[str, Room]) -> None:
        self.rooms = rooms
        self._show_pinned()

    def _show_pinned(self) -> None:
        room = self.rooms.get(self.lead)
        note = " ".join(room.note.split()) if room else ""
        self.pinned.setText(f"Pinned: {note}")
        self.pinned.setVisible(bool(note))

    def _open_room(self) -> None:
        self.opened.emit(self.lead)

    def _drop(self, lead: str) -> None:
        talk = self.talks.pop(lead)
        self.views.removeWidget(talk)
        talk.deleteLater()

    def _show(self, _index: int = 0) -> None:
        under = self.people.get(self.lead, [])
        self.who.setText(f"{self.lead} leads {', '.join(under)}")
        now = self.to.currentText()
        names = [ALL, self.lead, *under]
        self.to.clear()
        self.to.addItems(names)
        self.to.setCurrentText(now if now in names else self.lead)
        self.show_tasks(self.tasks)
        self._show_pinned()
        self._show_mail()

    def _show_mail(self) -> None:
        lead = self.lead
        if not lead or not self.isVisible():
            return
        people = {lead, *self.people[lead]}
        if not (talk := self.talks.get(lead)):
            talk = self.talks[lead] = Conversation()
            talk.setAccessibleName(f"Messages in the room of {lead}")
            talk.empty.setText("Nobody has written here yet.")
            self.views.addWidget(talk)
        self.views.setCurrentWidget(talk)
        mine = [m for m in self.mail.values() if in_room(m, people)]
        for number, parts in list(together(mine).items())[-MOST:]:
            if not (card := talk.mail.get(number)):
                card = talk.mail[number] = MessageCard(parts[0])
                talk.add(card)
            card.show_group(parts)

    def _send(self) -> None:
        text = self.words.toPlainText().strip()
        if text and self.lead:
            to, every = self.to.currentText(), self.to.currentIndex() == 0
            people = [self.lead, *self.people[self.lead]]
            self.written.emit(people if every else [to], text)
            self.words.clear()
