"""The window that sets who leads whom, and what a lead may do."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QPoint, QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFormLayout,
    QHBoxLayout,
    QScrollArea,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .agent_place import powers
from .hierarchy import RIGHTS, Place, Tree
from .page_window import Framed
from .theme import Combo, S, button, elided, label, wrapped

YOU = "You"


class AgentTree(QTreeWidget):
    """You at the top, and each agent under its lead. An agent can be dragged
    onto another."""

    moved = Signal(str, str)  # an agent, and its new lead or ""
    chosen = Signal(str)
    menu_wanted = Signal(str, QPoint)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("agentTree")
        self.setAccessibleName("Agents under their leads")
        self.setHeaderHidden(True)
        self.setIndentation(S["tree-indent"])
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.currentItemChanged.connect(
            lambda now, _old: now and self.chosen.emit(self.name(now))
        )

    def _menu(self, place: QPoint) -> None:
        item = self.itemAt(place)
        if item and self.name(item):
            there = self.viewport().mapToGlobal(place)
            self.menu_wanted.emit(self.name(item), there)

    @staticmethod
    def name(item: QTreeWidgetItem) -> str:
        return item.data(0, Qt.ItemDataRole.UserRole)

    def fill(self, tree: Tree, current: str) -> None:
        blocker = QSignalBlocker(self)
        self.clear()
        top = self._item(self, YOU, "")
        top.setFlags(top.flags() & ~Qt.ItemFlag.ItemIsDragEnabled)
        items = {"": top}
        names = sorted(tree.places, key=lambda n: len(tree.above(n)))
        for name in names:
            lead = next(iter(tree.above(name)), "")
            items[name] = self._item(items[lead], name, name)
        self.expandAll()
        self.setCurrentItem(items.get(current, top))
        blocker.unblock()

    @staticmethod
    def _item(parent, text: str, name: str) -> QTreeWidgetItem:
        item = QTreeWidgetItem(parent, [text])
        item.setData(0, Qt.ItemDataRole.UserRole, name)
        return item

    def dropEvent(self, event) -> None:
        """The tree is filled again once the change is saved."""
        target = self.itemAt(event.position().toPoint())
        dragged = self.currentItem()
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.ignore()
        if dragged:
            lead = self.name(target) if target else ""
            self.moved.emit(self.name(dragged), lead)


class ArrangeWindow(Framed):
    """Changes count at once. ``host`` is the main window and saves them."""

    def __init__(self, host, name: str) -> None:
        super().__init__(host, "Arrange agents")
        self.host = host
        self.name = name
        self.tree = AgentTree()
        self.lead = Combo()
        self.lead.setAccessibleName("Reports to")
        self.standin = Combo()
        self.standin.setAccessibleName("If it cannot decide")
        self.checks = {right: QCheckBox(t) for right, t in RIGHTS.items()}
        self.title = elided()
        self.title.setProperty("strong", True)
        self.about, self.problem = wrapped(), wrapped(dim=False)
        self.leads = QWidget()
        self.places: dict[str, Place] = {}  # as shown now
        self._lay_out()
        self._connect()
        self.resize(S["page-fit"] * 3 // 4, S["side-panel"] * 3 // 2)
        self.refresh()

    def _connect(self) -> None:
        self.tree.moved.connect(self._move)
        self.tree.chosen.connect(self._choose)
        self.tree.menu_wanted.connect(self.host.named_menu)
        self.lead.activated.connect(
            lambda i: self._move(self.name, self.lead.itemData(i))
        )
        self.standin.activated.connect(
            lambda i: self._change(standin=self.standin.itemData(i))
        )
        for check in self.checks.values():
            check.clicked.connect(self._rights_chosen)

    def _lay_out(self) -> None:
        self.setMinimumWidth(S["side-panel"] + 2 * S["card-min"])
        both = QHBoxLayout()
        both.setContentsMargins(0, 0, 0, 0)
        both.setSpacing(0)
        both.addWidget(self.tree, 1)
        both.addWidget(self._side())
        self.body.addLayout(both, 1)
        close = button("Close", self.accept, primary=True)
        close.setDefault(True)
        rules = button("Rules…", self.host.show_rules)
        rules.setToolTip("What always comes to you, even under a lead")
        note = elided("Changes count at once.", dim=True)
        self.add_buttons(note, rules, close)

    def _side(self) -> QScrollArea:
        """What is set for the chosen agent."""
        side = QVBoxLayout()
        side.setContentsMargins(*([S["dialog-margin"]] * 4))
        side.setSpacing(S["gap-group"])
        form = self.form = QFormLayout()
        form.setSpacing(S["gap"])
        form.addRow("Reports to", self.lead)
        side.addWidget(self.title)
        side.addLayout(form)
        side.addWidget(self.leads)
        side.addWidget(self.about)
        side.addWidget(self.problem)
        side.addStretch(1)
        self._lay_out_rights()
        holder = QWidget(objectName="log")
        holder.setLayout(side)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(holder)
        area.setFixedWidth(S["side-panel"])
        return area

    def _lay_out_rights(self) -> None:
        column = QVBoxLayout(self.leads)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(S["gap"])
        column.addWidget(label("For the agents under it, it may", strong=True))
        for check in self.checks.values():
            column.addWidget(check)
        form = QFormLayout()
        form.setSpacing(S["gap"])
        form.addRow("If it cannot decide", self.standin)
        column.addLayout(form)

    # --- showing -------------------------------------------------------------

    def refresh(self) -> None:
        """Show the agents as they stand now."""
        tree = self.host.agent_tree()
        self.places = tree.places
        if self.name not in tree.places:
            self.name = ""
        self.tree.fill(tree, self.name)
        self._show_chosen()

    def _show_chosen(self) -> None:
        """The tree itself stays as it is, as it may be in a drag."""
        tree = self.host.agent_tree()
        place = tree.places.get(self.name)
        self.title.setText(self.name or YOU)
        self.form.setRowVisible(self.lead, bool(place))
        self.leads.setVisible(bool(place))
        self._show_lead(tree)
        self._show_rights(tree, place)

    def _show_lead(self, tree: Tree) -> None:
        names = [n for n in tree.places if not tree.circle(self.name, n)]
        self._offer(self.lead, [("You", ""), *((n, n) for n in names)])
        now = next(iter(tree.above(self.name)), "")
        self.lead.setCurrentIndex(max(self.lead.findData(now), 0))

    @staticmethod
    def _offer(box: Combo, choices: list[tuple[str, str]]) -> None:
        box.clear()
        for text, value in choices:
            box.addItem(text, value)

    def _show_rights(self, tree: Tree, place: Place | None) -> None:
        if not place:
            self.about.setText(
                "You have the last word. Drag an agent onto the one that "
                "should lead it, or choose it and change “Reports to”."
            )
            return
        for right, check in self.checks.items():
            check.setChecked(place.may(right))
        below = tree.below(self.name)
        others = [n for n in tree.places if n != self.name and n not in below]
        self._offer(
            self.standin,
            [("Its requests come to you", "")]
            + [(f"{n} decides for it", n) for n in others],
        )
        self.standin.setCurrentIndex(
            max(self.standin.findData(place.standin), 0)
        )
        self.about.setText(self._note(tree, place, below))

    def _note(self, tree: Tree, place: Place, below: list[str]) -> str:
        above = next(iter(tree.above(self.name)), "you")
        if not below:
            return (
                f"{self.name} leads no one yet. Drag an agent onto it to make "
                "it a lead."
            )
        text = f"{powers(place)} Its own requests go to {above}."
        if place.website and place.may("commands"):
            text += (
                " The website sees every request and writes every answer of "
                "this lead."
            )
        return text

    # --- changing ------------------------------------------------------------

    def _choose(self, name: str) -> None:
        self.name = name
        self.say("")
        self._show_chosen()

    def say(self, problem: str) -> None:
        self.problem.setText(f"✕ {problem}" if problem else "")

    def _try(self, work, *args) -> None:
        try:
            work(*args)
            self.say("")
        except (ValueError, OSError) as e:
            self.say(str(e))
        self.refresh()

    def _move(self, name: str, lead: str) -> None:
        self.say(self.host.put_under(name, lead))
        self.refresh()

    def _change(self, **values) -> None:
        self._try(self.host.change_lead, self.name, values)

    def _rights_chosen(self) -> None:
        chosen = {r: check.isChecked() for r, check in self.checks.items()}
        rights = self.host.agent_tree().places[self.name].rights
        if chosen["commands"] == self.host.agent_tree().places[self.name].may(
            "commands"
        ):
            del chosen["commands"]  # as is usual for its kind, unless chosen
        self._change(rights=replace(rights, **chosen))
