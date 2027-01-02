"""The window with the limits that count for all agents."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QSpinBox,
    QVBoxLayout,
)

from .api_fields import LimitField
from .page_window import Framed
from .rules import KEPT_DAYS, Rules
from .theme import S, button, label, refresh_state, wrapped

ALWAYS = {
    "ask_git": "Git push and other Git writes",
    "ask_secret": "Files that may hold secrets",
    "ask_outside": "MCP tools, the network and files outside the project",
}


class Count(QSpinBox):
    """A whole number, where 0 switches a limit off."""

    def __init__(self, value: int, name: str, unit: str, most: int) -> None:
        super().__init__(minimum=0, maximum=most)
        self.setAccessibleName(name)
        self.setSuffix(f" {unit}")
        self.setSpecialValueText("No limit")
        self.setToolTip("0 means no limit")
        self.setValue(value)


class RulesWindow(Framed):
    """``host`` is the main window. It saves what was set."""

    def __init__(self, host, rules: Rules, dollars: float) -> None:
        super().__init__(host, "Rules for all agents")
        self.host = host
        self.saved_before = rules.save
        self.row = Count(
            rules.in_a_row, "In a row without you", "messages", 999
        )
        self.minute = Count(
            rules.a_minute, "From one agent", "messages a minute", 999
        )
        self.patience = Count(
            rules.patience, "No answer after", "minutes", 24 * 60
        )
        self.money = LimitField(dollars)
        self.save = QCheckBox(
            f"Save conversations and messages for {KEPT_DAYS} days"
        )
        self.save.setChecked(rules.save)
        self.save.toggled.connect(self._show_saving)
        self.always = self._always(rules)
        self.about = wrapped()
        self.problem = wrapped(dim=False)
        refresh_state(self.problem, "fail")
        self.problem.hide()
        self._lay_out()
        self._show_saving()
        self.row.setFocus()
        self.setMinimumWidth(S["side-panel"] + S["card-min"])

    @staticmethod
    def _always(rules: Rules) -> dict[str, QCheckBox]:
        checks = {name: QCheckBox(text) for name, text in ALWAYS.items()}
        for name, check in checks.items():
            check.setChecked(getattr(rules, name))
            check.setToolTip(
                "Without the tick, a lead that may approve commands decides "
                "this too"
            )
        return checks

    def _lay_out(self) -> None:
        column = QVBoxLayout()
        column.setContentsMargins(*([S["dialog-margin"]] * 4))
        column.setSpacing(S["gap-group"])
        talk = wrapped(
            "Agents write to each other freely. These limits stop talk that "
            "never ends."
        )
        for part in (
            label("Messages", strong=True),
            talk,
            self._limits(),
            label("Always comes to you, even under a lead", strong=True),
            *self.always.values(),
            label("What is saved", strong=True),
            self.save,
            self.about,
            self.problem,
        ):
            column.addWidget(part)
        holder = QFrame()
        holder.setLayout(column)
        self.body.addWidget(holder, 1)
        self.ok = button("OK", self._accept, primary=True)
        self.ok.setDefault(True)
        self.add_buttons(None, self.ok, button("Cancel", self.reject))

    def _limits(self) -> QFrame:
        """Each limit, and what happens at it."""
        frame = QFrame()
        grid = QGridLayout(frame)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(S["gap"])
        grid.setColumnStretch(2, 1)
        for line, (title, field, effect) in enumerate(
            (
                ("In a row without you", self.row, "Then both are paused."),
                ("From one agent", self.minute, "More than this wait."),
                ("No answer after", self.patience, "Then the sender is told."),
                ("", None, ""),
                ("All API agents", self.money, "A day. Websites do not count."),
            )
        ):
            if not field:
                grid.addWidget(label("Money", strong=True), line, 0)
                grid.setRowMinimumHeight(line, S["rail"])
                continue
            field.setFixedWidth(S["card-min"] + S["rail"])
            name = label(title)
            name.setBuddy(field)
            grid.addWidget(name, line, 0)
            grid.addWidget(field, line, 1)
            grid.addWidget(label(effect, dim=True), line, 2)
        return frame

    def _show_saving(self, _on: bool = True) -> None:
        if self.save.isChecked():
            text = (
                "In the folder of Bear Harness on this computer, never your "
                "keys. What you or an AI write in a chat is saved as it is, "
                "so a password typed there is too."
            )
        elif self.saved_before:
            text = (
                "⚠ With OK, all conversations and messages saved so far are "
                "deleted. Messages that wait are lost when Bear Harness "
                "closes."
            )
        else:
            text = "Messages that wait are lost when Bear Harness closes."
        self.about.setText(text)

    def rules(self) -> Rules:
        return Rules(
            self.row.value(),
            self.minute.value(),
            self.patience.value(),
            self.save.isChecked(),
            *(check.isChecked() for check in self.always.values()),
        )

    def _accept(self) -> None:
        try:
            self.host.set_rules(self.rules(), self.money.value())
        except OSError as e:
            self.problem.setText(f"✕ This could not be saved: {e}")
            self.problem.show()
            return
        self.accept()
