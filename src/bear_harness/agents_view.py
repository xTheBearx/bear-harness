"""The Agents view: who is there, how they stand and who needs the user."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QLineEdit,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .agent_drag import DropOut
from .agent_table import STATES, AgentTable, Card, Row
from .browser_pane import PageBar
from .decision_card import DecisionsPane
from .messages_view import MessagesPane
from .rooms_view import RoomsPane
from .schedules_view import SchedulesPane
from .sites import Site
from .theme import Options, S, allow, button, elided, label, row


class Need(QFrame):
    """A line about an agent that waits, with the button that helps."""

    attended = Signal(object)  # the key of the agent

    def __init__(self) -> None:
        super().__init__(objectName="note")
        self.key: object = None
        self.words = elided()
        self.help = button("", lambda: self.attended.emit(self.key))
        self.setLayout(
            row(
                label("⚠"),
                self.words,
                self.help,
                margins=(S["gap-group"], S["gap"], S["gap"], S["gap"]),
            )
        )
        self.layout().setStretch(1, 1)
        self.hide()

    def show_first(self, rows: list[Row]) -> None:
        waiting = [r for r in rows if r.kind == "waits"]
        self.setVisible(bool(waiting))
        if not waiting:
            self.key = None
            return
        first = waiting[0]
        self.key = first.key
        more = f"  ({len(waiting) - 1} more)" if len(waiting) > 1 else ""
        self.words.setText(f"{first.name}: {first.state}{more}")
        self.help.setText(f"Go to {first.name}")


class AgentsPane(QWidget):
    """Figures, the first thing that waits, and the agents or messages."""

    created = Signal()
    api_created = Signal()
    outside_created = Signal()
    page_wanted = Signal()

    def __init__(self) -> None:
        super().__init__(objectName="centre")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.rows: list[Row] = []
        self.table = AgentTable()
        self.need = Need()
        self.cards = {kind: Card(kind) for kind in STATES}
        for card in self.cards.values():
            card.clicked.connect(lambda _=False, c=card: self._only(c))
        self.messages = MessagesPane()
        self.decisions = DecisionsPane()
        self.rooms = RoomsPane()
        self.schedules = SchedulesPane()
        self.none = label("", dim=True)
        self.none.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lay_out(self._toolbar())
        find = QShortcut(QKeySequence.StandardKey.Find, self)
        find.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        find.activated.connect(self.filter.setFocus)

    def _toolbar(self) -> QFrame:
        new = button("New website agent…", self.created.emit, primary=True)
        new.setToolTip("Set up an agent that works through a chat website")
        self.new = new
        self.new_api = button("New API agent…", self.api_created.emit)
        self.new_api.setToolTip(
            "Set up an agent that works with a key, or with a model on this "
            "computer"
        )
        self.new_outside = button(
            "New outside agent…", self.outside_created.emit
        )
        self.new_outside.setToolTip(
            "Set up Claude Code, Codex or another agent on this computer"
        )
        self.page = button("Show page", self.page_wanted.emit)
        self._more_controls()
        self.filter = QLineEdit(placeholderText="Filter  (Ctrl+F)")
        self.filter.setAccessibleName("Filter agents or messages")
        self.filter.setFixedWidth(S["card-min"] + S["rail"])
        self.filter.textChanged.connect(self._show)
        return PageBar(
            [
                row(self.sections, None),
                row(new, self.new_api, self.new_outside, self.page, None),
                row(*self.all, None, self.filter),
            ],
            1,
        )

    def show_page_button(self, site: Site | None) -> None:
        """Only an agent on a website has a page to show."""
        has = bool(site) and not site.pageless
        self.page.setEnabled(has)
        why = "This agent has no page" if site else "Choose an agent first"
        tip = "Show the page of the chosen agent in a window"
        self.page.setToolTip(tip if has else why)

    def _more_controls(self) -> None:
        self.rules = button("Rules…")
        self.rules.setToolTip(
            "Limits for messages and money, and what is saved"
        )
        self.several = button("Ask several…")
        self.several.setToolTip(
            "Ask several agents the same and go on with the best answer"
        )
        self.arrange = button("Arrange…")
        self.arrange.setToolTip("Choose who leads whom, and what leads may do")
        self.copies = button("Copies…")
        self.all = (self.several, self.arrange, self.copies, self.rules)
        self.copies.setToolTip(
            "See what agents changed in their own copies, and bring it in"
        )
        self.sections = Options(
            ["Agents", "Messages", "Decisions", "Rooms", "Schedules"],
            name="Show",
        )
        self.sections.currentIndexChanged.connect(self._section)

    def _lay_out(self, bar: QFrame) -> None:
        inner = QVBoxLayout()
        inner.setContentsMargins(*([S["gap-group"]] * 4))
        inner.setSpacing(S["gap-group"])
        self.figures = QWidget()
        self.figures.setLayout(row(*self.cards.values()))
        inner.addWidget(self.figures)
        inner.addWidget(self.need)
        agents = QWidget()
        listed = QVBoxLayout(agents)
        listed.setContentsMargins(0, 0, 0, 0)
        listed.setSpacing(S["gap-group"])
        listed.addWidget(self.table, 1)
        listed.addWidget(DropOut(self.table))
        listed.addWidget(self.none)
        self.lists = QStackedWidget()
        self.lists.addWidget(agents)
        self.lists.addWidget(self.messages)
        self.lists.addWidget(self.decisions)
        self.lists.addWidget(self.rooms)
        self.lists.addWidget(self.schedules)
        inner.addWidget(self.lists, 1)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(bar)
        column.addLayout(inner, 1)

    def _section(self, index: int) -> None:
        """Show the agents or the messages between them."""
        self.lists.setCurrentIndex(index)
        self.figures.setVisible(index == 0)
        allow(
            self.filter,
            self.lists.currentWidget() is not self.rooms,
            "Rooms have nothing to filter.",
        )

    def show_rows(self, rows: list[Row], current: object) -> None:
        self.rows, self.table.current = rows, current
        for kind, card in self.cards.items():
            card.count(sum(r.kind == kind for r in rows))
        self.need.show_first(rows)
        self._show()

    def _only(self, card: Card) -> None:
        for other in self.cards.values():
            if other is not card:
                other.setChecked(False)
        self.show_rows(self.rows, self.table.current)

    def _show(self) -> None:
        kinds = [k for k, card in self.cards.items() if card.isChecked()]
        words = self.filter.text().casefold().split()
        self.messages.filter(self.filter.text())
        self.decisions.filter(self.filter.text())
        self.schedules.filter(self.filter.text())
        shown = [
            r
            for r in self.rows
            if (not kinds or r.kind in kinds)
            and all(w in " ".join(r.cells()).casefold() for w in words)
        ]
        self.table.fill(shown)
        self.none.setVisible(not shown)
        self.none.setText("No agent fits. Clear the filter to see all.")

    def clear_filter(self) -> bool:
        """Undo the filter, if there is one."""
        filtered = self.filter.text() or any(
            card.isChecked() for card in self.cards.values()
        )
        self.filter.clear()
        for card in self.cards.values():
            card.setChecked(False)
        self.show_rows(self.rows, self.table.current)
        return bool(filtered)
