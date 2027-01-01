"""The window with the limits that count for all agents."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QFrame,
    QSpinBox,
    QVBoxLayout,
)

from .api_fields import LimitField
from .page_window import Framed
from .rules import KEPT_DAYS, Rules
from .theme import S, button, label, refresh_state, row, wrapped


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
        self.about = wrapped()
        self.problem = wrapped(dim=False)
        refresh_state(self.problem, "fail")
        self.problem.hide()
        self._lay_out()
        self._show_saving()
        self.row.setFocus()
        self.setMinimumWidth(S["side-panel"] + S["card-min"])

    def _lay_out(self) -> None:
        column = QVBoxLayout()
        column.setContentsMargins(*([S["dialog-margin"]] * 4))
        column.setSpacing(S["gap-group"])
        column.addWidget(label("Messages", strong=True))
        column.addWidget(
            wrapped(
                "Agents write to each other freely. These limits stop talk "
                "that never ends."
            )
        )
        column.addLayout(self._limits())
        column.addWidget(label("Money", strong=True))
        column.addLayout(
            self._form(
                ("All API agents", self.money, "A day. Websites do not count.")
            )
        )
        column.addWidget(label("What is saved", strong=True))
        column.addWidget(self.save)
        column.addWidget(self.about)
        column.addWidget(self.problem)
        holder = QFrame()
        holder.setLayout(column)
        self.body.addWidget(holder, 1)
        self.ok = button("OK", self._accept, primary=True)
        self.ok.setDefault(True)
        self.add_buttons(None, self.ok, button("Cancel", self.reject))

    def _limits(self) -> QFormLayout:
        return self._form(
            ("In a row without you", self.row, "Then both are paused."),
            ("From one agent", self.minute, "More than this wait."),
            ("No answer after", self.patience, "Then the sender is told."),
        )

    @staticmethod
    def _form(*lines) -> QFormLayout:
        form = QFormLayout()
        form.setSpacing(S["gap"])
        for title, field, effect in lines:
            field.setFixedWidth(S["card-min"] + S["rail"])
            name = label(title)
            name.setFixedWidth(S["card-min"])  # the same in both forms
            name.setBuddy(field)
            form.addRow(name, row(field, label(effect, dim=True), None))
        return form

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
        )

    def _accept(self) -> None:
        try:
            self.host.set_rules(self.rules(), self.money.value())
        except OSError as e:
            self.problem.setText(f"✕ This could not be saved: {e}")
            self.problem.show()
            return
        self.accept()
