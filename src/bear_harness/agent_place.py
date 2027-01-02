"""Where an agent stands among the others, for the About page."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFormLayout, QVBoxLayout, QWidget

from .agent_roles import LeadField
from .hierarchy import Place, Tree
from .theme import S, allow, button, elided, group_heading, row, wrapped


def powers(place: Place) -> str:
    """What a lead decides, in a few words."""
    edits, commands = place.may("edits"), place.may("commands")
    if edits and commands:
        return "It may approve their edits and commands."
    if edits or commands:
        what = "edits" if edits else "commands"
        return f"It may approve their {what}. The rest comes to you."
    return "It gives them tasks. You approve what they do."


class PlaceFacts(QWidget):
    """Its lead, and the agents under it."""

    arranged = Signal()
    moved = Signal(str)  # to another lead, or "" for the user
    taken_back = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.lead, self.led = LeadField(), elided()
        self.lead.chosen.connect(self.moved)
        self.may = wrapped()
        self.arrange = button("Arrange…", self.arranged.emit)
        self.arrange.setToolTip("Choose who leads whom, and what leads may do")
        self.back = button("Take authority back", self.taken_back.emit)
        self.back.setToolTip("It decides nothing any more")
        self.form = QFormLayout()
        self.form.setSpacing(S["gap"])
        self.form.addRow("Reports to", self.lead)
        self.form.addRow("Leads", self.led)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(S["gap"])
        column.addWidget(group_heading("Place among the agents"))
        column.addLayout(self.form)
        column.addWidget(self.may)
        column.addLayout(row(self.arrange, self.back, None))

    def show_place(self, name: str, tree: Tree) -> None:
        place = tree.places.get(name, Place())
        led = tree.led_by(name)
        others = [n for n in tree.places if not tree.circle(name, n)]
        self.lead.offer(others, next(iter(tree.above(name)), ""))
        allow(self.lead, name in tree.places, "Save this agent first.")
        self.led.setText(", ".join(led))
        self.form.setRowVisible(self.led, bool(led))
        self.may.setText(powers(place))
        self.may.setVisible(bool(led))
        decides = place.may("edits") or place.may("commands")
        self.back.setVisible(bool(led) and decides)
