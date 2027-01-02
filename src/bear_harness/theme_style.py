"""Qt metrics, theme colors and painted indicators for Bear controls."""

from __future__ import annotations

from PySide6.QtCore import (
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QProxyStyle,
    QRadioButton,
    QSizePolicy,
    QStyle,
    QWidget,
)

from .design import TOKENS

S, T, M = TOKENS["sizes"], TOKENS["text"], TOKENS["motion"]


def _colors(scheme: str) -> dict[str, str]:
    colors = TOKENS["colors"][scheme] | TOKENS["code"][scheme]
    # Existing highlighters and status lights also use these shorter names.
    aliases = {
        "bg": "window",
        "raised": "chrome",
        "line": "border",
        "dim": "muted",
        "editor": "content",
        "current": "chrome",
        "select": "selection",
        "ok": "pass",
        "bad": "fail",
        "special": "preprocessor",
        "on_accent": "on-accent",
    }
    colors.update({alias: colors[name] for alias, name in aliases.items()})
    # Tint changed source lines without sacrificing syntax highlighting.
    for key, state in (("added", "pass"), ("removed", "fail")):
        base, tint = QColor(colors["content"]), QColor(colors[state])
        colors[key] = QColor(
            *(
                round((a * 4 + b) / 5)
                for a, b in zip(base.getRgb(), tint.getRgb(), strict=True)
            )
        ).name()
    return colors


C = _colors("dark")


def row(*items, margins=(0, 0, 0, 0), spacing=S["gap"]) -> QHBoxLayout:
    out = QHBoxLayout()
    out.setContentsMargins(*margins)
    out.setSpacing(spacing)
    for item in items:
        if item is None:
            out.addStretch(1)
        elif isinstance(item, QWidget):
            out.addWidget(item)
        else:
            out.addLayout(item)
    return out


def calm() -> bool:
    """Whether the system asks for less motion."""
    hints = QApplication.styleHints()
    accessibility = getattr(hints, "accessibility", lambda: None)()
    return (
        hasattr(accessibility, "motionPreference")
        and accessibility.motionPreference().name == "ReducedMotion"
    )


class Options(QFrame):
    """A single keyboard stop with real radio buttons and a moving highlight."""

    currentIndexChanged = Signal(int)

    def __init__(self, choices: list[str], name: str = "Theme") -> None:
        super().__init__(objectName="options", accessibleName=name)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self._group = QButtonGroup(self)
        self._pill = QFrame(self, objectName="pill")
        self._animation = QPropertyAnimation(self._pill, b"geometry", self)
        self._animation.setDuration(M["slide-ms"])
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._row = row(spacing=0)
        self.setLayout(self._row)
        self.setFixedHeight(S["bar-button"])
        for index, choice in enumerate(choices):
            item = QRadioButton(choice)
            item.setSizePolicy(
                QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding
            )
            item.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self._group.addButton(item, index)
            self._row.addWidget(item)
        self._group.idClicked.connect(self._select)
        self.setCurrentIndex(0)

    def currentIndex(self) -> int:
        return self._group.checkedId()

    def currentText(self) -> str:
        return self._group.checkedButton().text()

    def setCurrentText(self, text: str) -> None:
        for i, item in enumerate(self._group.buttons()):
            if item.text() == text:
                self.setCurrentIndex(i)
                return

    def setCurrentIndex(self, index: int) -> None:
        if item := self._group.button(index):
            item.setChecked(True)
            self._select(index, animate=False)

    def _select(self, index: int, animate: bool = True) -> None:
        item = self._group.button(index)
        if item == self.focusProxy():
            return
        previous = self.focusProxy()
        item.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setFocusProxy(item)
        if previous:
            if previous.hasFocus():
                item.setFocus()
            previous.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._animation.stop()
        if (
            animate
            and not calm()
            and self.isVisible()
            and QApplication.isEffectEnabled(Qt.UIEffect.UI_General)
        ):
            self._animation.setStartValue(self._pill.geometry())
            self._animation.setEndValue(item.geometry())
            self._animation.start()
        else:
            self._pill.setGeometry(item.geometry())
        self.currentIndexChanged.emit(index)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._animation.stop()
        self._pill.setGeometry(self._group.checkedButton().geometry())


class _Style(QProxyStyle):
    """Metrics and check marks the Qt style sheet cannot specify."""

    def styleHint(self, hint, option=None, widget=None, returnData=None):
        if hint == QStyle.StyleHint.SH_ToolTip_WakeUpDelay:
            return M["tooltip-delay-ms"]
        if hint == QStyle.StyleHint.SH_DialogButtonLayout:
            # The one that acts, and then Cancel, on every computer.
            return QDialogButtonBox.ButtonLayout.WinLayout.value
        if hint in (
            QStyle.StyleHint.SH_ComboBox_Popup,
            QStyle.StyleHint.SH_Menu_FadeOutOnHide,
            QStyle.StyleHint.SH_Menu_FlashTriggeredItem,
        ):
            return 0
        return super().styleHint(hint, option, widget, returnData)

    def pixelMetric(self, metric, option=None, widget=None):
        pm = QStyle.PixelMetric
        if metric in (
            pm.PM_IndicatorHeight,
            pm.PM_IndicatorWidth,
            pm.PM_ExclusiveIndicatorHeight,
            pm.PM_ExclusiveIndicatorWidth,
        ):
            return S["indicator"]
        if metric == pm.PM_SplitterWidth:
            return S["splitter"]
        return super().pixelMetric(metric, option, widget)

    def sizeFromContents(self, kind, option, size, widget=None):
        result = super().sizeFromContents(kind, option, size, widget)
        # A list can calculate its row positions before Qt polishes its style
        # sheet.
        if kind == QStyle.ContentsType.CT_ItemViewItem:
            result.setHeight(max(result.height(), S["list-row"]))
        return result

    def drawPrimitive(self, element, option, painter, widget=None):
        pe = QStyle.PrimitiveElement
        if element in (pe.PE_IndicatorSpinUp, pe.PE_IndicatorSpinDown):
            self._spin(element, option, painter)
            return
        if element not in (pe.PE_IndicatorCheckBox, pe.PE_IndicatorRadioButton):
            return super().drawPrimitive(element, option, painter, widget)
        if isinstance(widget, QRadioButton) and isinstance(
            widget.parentWidget(), Options
        ):
            return
        self._indicator(element, option, painter)

    def _spin(self, element, option, painter):
        pe, state = QStyle.PrimitiveElement, QStyle.StateFlag
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(
            QColor(
                C["text" if option.state & state.State_Enabled else "disabled"]
            )
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.translate(QRectF(option.rect).center())
        if element == pe.PE_IndicatorSpinDown:
            painter.rotate(180)
        painter.drawPolygon(
            QPolygonF([QPointF(-4, 2), QPointF(0, -2), QPointF(4, 2)])
        )
        painter.restore()

    def _indicator(self, element, option, painter):
        pe, state = QStyle.PrimitiveElement, QStyle.StateFlag
        marked = option.state & (state.State_On | state.State_NoChange)
        focused = option.state & state.State_HasFocus
        edge = "accent" if focused or marked else "divider"
        if not option.state & state.State_Enabled:
            edge = "disabled"
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = S["focus-line"] if focused else S["line"]
        painter.setPen(QPen(QColor(C[edge]), width))
        painter.setBrush(QColor(C[edge if marked else "panel"]))
        rect = QRectF(option.rect)
        rect.adjust(width / 2, width / 2, -width / 2, -width / 2)
        if element == pe.PE_IndicatorRadioButton:
            painter.drawEllipse(rect)
            if marked:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(C["on-accent"]))
                painter.drawEllipse(
                    rect.center(), S["field-pad"], S["field-pad"]
                )
        else:
            self._checkbox(painter, rect, marked, option.state)
        painter.restore()

    def _checkbox(self, painter, rect, marked, flags):
        painter.drawRoundedRect(rect, S["radius-control"], S["radius-control"])
        if marked:
            painter.translate(rect.center())
            painter.setPen(QPen(QColor(C["on-accent"]), S["mark-line"]))
            if flags & QStyle.StateFlag.State_NoChange:
                painter.drawLine(-4, 0, 4, 0)
            else:
                tick = QPolygonF(
                    [QPointF(-4, 0), QPointF(-1, 3), QPointF(4, -3)]
                )
                painter.drawPolyline(tick)
