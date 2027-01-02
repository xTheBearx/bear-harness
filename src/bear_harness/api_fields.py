"""The key, the model and the limit in the forms of API agents."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QLineEdit,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .api_formats import Model
from .api_service import OUTPUT, VARIABLES, ApiSetup, variable_problem
from .theme import Combo, S, label, row, wrapped
from .theme_style import Options

SAVED = (
    "It is saved in the key store of your system, not in a file, and is sent "
    "to this address only. Leave this empty to use the one saved before."
)


class LimitField(QDoubleSpinBox):
    """Dollars a day for all API agents."""

    def __init__(self, dollars: float) -> None:
        super().__init__(
            minimum=0, maximum=10_000, singleStep=0.5, decimals=2, prefix="$"
        )
        self.setAccessibleName("At most a day")
        self.setSpecialValueText("No limit")  # for 0
        self.setToolTip(
            "0 means no limit. At a limit no more is sent until tomorrow, but "
            "a request that is already on its way can go a little over it."
        )
        self.setValue(dollars)


def _column(widget: QWidget, *items) -> None:
    column = QVBoxLayout(widget)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(S["gap"])
    for item in items:
        if isinstance(item, QWidget):
            column.addWidget(item)
        else:
            column.addLayout(item)


class KeyField(QWidget):
    """A key to type, or the name of a variable that holds one."""

    edited = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.place = Options(
            ["From the key store", "From a variable"], name="Key"
        )
        self.secret = QLineEdit(placeholderText="Paste a key")
        self.secret.setAccessibleName("Key")
        self.secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.named = QLineEdit()
        self.named.setAccessibleName("Name of the variable")
        self.fields = QStackedWidget()
        self.fields.addWidget(self.secret)
        self.fields.addWidget(self.named)
        self.fields.setFixedHeight(self.secret.sizeHint().height())
        self.note = wrapped()
        self.no_store = ""
        _column(self, row(self.place, None), self.fields, self.note)
        self.place.currentIndexChanged.connect(self._place_chosen)
        self.secret.textChanged.connect(self.edited)
        self.named.textChanged.connect(self.edited)
        self._show()

    def _place_chosen(self, _index: int) -> None:
        self._show()
        self.edited.emit()

    def _show(self) -> None:
        stored = self.place.currentIndex() == 0
        self.fields.setCurrentIndex(self.place.currentIndex())
        self.note.setText(
            (f"⚠ {self.no_store}" if self.no_store else SAVED)
            if stored
            else "It is read from this variable each time a request is made. "
            "Bear Harness does not save it."
        )

    def show_store(self, problem: str) -> None:
        """Say so if the system has no place for keys."""
        self.no_store = problem
        self._show()

    def show_provider(self, provider: str) -> None:
        self.secret.clear()
        self.named.setText(VARIABLES.get(provider, ""))

    def show_variable(self, name: str) -> None:
        if name:
            self.named.setText(name)
        self.place.setCurrentIndex(int(bool(name)))

    def typed(self) -> str:
        """A new key, if the key store is chosen."""
        stored = self.place.currentIndex() == 0
        return self.secret.text().strip() if stored else ""

    def variable(self) -> str:
        """Raises ValueError for what cannot be a name."""
        if self.place.currentIndex() == 0:
            return ""
        name = self.named.text().strip()
        if problem := variable_problem(name):
            raise ValueError(problem)
        return name


class ModelField(QWidget):
    """The models that the check found, or a name to type."""

    chosen = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.list = Combo()
        self.typed = QLineEdit(placeholderText="Name of the model")
        for field in (self.list, self.typed):
            field.setAccessibleName("Model")
        self.later = label("Shown after the check", dim=True)
        self.later.setMinimumHeight(self.typed.sizeHint().height())
        self.price_in, self.price_out = self._price(), self._price()
        self.price_in.setAccessibleName("Price for reading")
        self.price_out.setAccessibleName("Price for answers")
        self._price_rows()
        _column(self, self.later, self.list, self.typed, self.prices)
        self.models: list[Model] = []
        self.wanted = ""  # the model that the agent had
        self.clear()
        self.list.currentIndexChanged.connect(lambda _: self.chosen.emit())
        self.typed.textChanged.connect(lambda _: self.chosen.emit())
        self.setFocusProxy(self.list)

    def _price_rows(self) -> None:
        self.prices = QWidget()
        _column(
            self.prices,
            row(
                label("Reads for", dim=True),
                self.price_in,
                label("answers for", dim=True),
                self.price_out,
                None,
            ),
            wrapped(
                "Dollars for a million tokens, from the provider's price "
                "list. Without them the cost is not measured, and a limit "
                "you set cannot count this agent."
            ),
        )

    @staticmethod
    def _price() -> QDoubleSpinBox:
        # One step under nothing stands for a price that nobody entered.
        box = QDoubleSpinBox(
            minimum=-0.01, maximum=10_000, singleStep=0.1, prefix="$"
        )
        box.setSpecialValueText("Not known")
        box.setValue(-0.01)
        return box

    def clear(self) -> None:
        self.models = []
        self.list.clear()
        self.typed.clear()
        self._show(False)
        self.ask_price(False)

    def _show(self, checked: bool) -> None:
        self.later.setVisible(not checked)
        self.list.setVisible(checked and bool(self.models))
        self.typed.setVisible(checked and not self.models)
        self.setFocusProxy(self.list if self.models else self.typed)

    def show_setup(self, setup: ApiSetup) -> None:
        self.wanted = setup.model
        for box, price in (
            (self.price_in, setup.price_in),
            (self.price_out, setup.price_out),
        ):
            box.setValue(-0.01 if price is None else price)

    def show_models(self, models: list[Model]) -> None:
        before = self.name() or self.wanted
        self.models = models
        self.list.clear()
        self.list.addItems([one.name for one in models])
        self.list.setCurrentIndex(max(0, self.list.findText(before)))
        if not models:
            self.typed.setText(before)
        self._show(True)

    def ask_price(self, wanted: bool) -> None:
        self.prices.setVisible(wanted)

    def name(self) -> str:
        if self.models:
            return self.list.currentText()
        return self.typed.text().strip()

    def apply(self, setup: ApiSetup) -> ApiSetup:
        """Add the model, and its price if one was entered."""
        sizes = {one.name: one.output for one in self.models}
        name = self.name()
        # One price alone says nothing about the cost.
        both = self.price_in.value() >= 0 and self.price_out.value() >= 0
        asked = both and not self.prices.isHidden()
        return replace(
            setup,
            model=name,
            output=sizes.get(name, OUTPUT),
            price_in=self.price_in.value() if asked else None,
            price_out=self.price_out.value() if asked else None,
        )
