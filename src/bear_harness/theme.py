"""Bear Design tokens, application palette and shared controls."""

from __future__ import annotations

import html
import sys
from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QFontMetrics,
    QIcon,
    QPainter,
    QPalette,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProxyStyle,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QStyle,
    QStyleOptionComboBox,
    QStylePainter,
    QToolButton,
    QToolTip,
    QWidget,
)

from .design import TOKENS

_BASE = Path(__file__).parent
S, T, M = TOKENS["sizes"], TOKENS["text"], TOKENS["motion"]
_FONTS = TOKENS["fonts"]
_SHEET = (_BASE / "theme.qss").read_text(encoding="utf-8")
_BADGES: dict[str, QIcon] = {}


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


def _sheet() -> str:
    # The extra focus line occupies one pixel of padding, keeping rows still.
    inset = S["focus-line"] - S["line"]
    height = QFontMetrics(QApplication.font()).height()
    above = (S["menu-row"] - height) // 2
    below = S["menu-row"] - height - above
    return _SHEET % {
        "menu-top": above,
        "menu-bottom": below,
        "menu-title-top": above + S["line"],
        "menu-title-bottom": below + S["line"],
        "views-inner": S["views-bar"] - S["mark-line"] - S["line"],
        "field-inner": S["bar-button"] - 2 * (S["field-pad"] + S["line"]),
        **C,
        **S,
        **T,
        **_FONTS["weights"],
        "mono-family": _FONTS["mono"][0],
        "bar-inner": S["bar-button"] - 2 * S["line"],
        "toggle-radius": S["bar-button"] // 2,
        "bar-focus-inner": S["bar-button"] - 2 * S["focus-line"],
        "bar-focus-pad": S["bar-button-pad"] - inset,
        "tab-inner": S["tab-row"] - S["line"] - S["mark-line"],
        "focus-x": S["button-pad-x"] - inset,
        "focus-y": S["button-pad-y"] - inset,
        "field-focus-pad": S["field-pad"] - inset,
    }


class _Style(QProxyStyle):
    """Metrics and check marks the Qt style sheet cannot specify."""

    def styleHint(self, hint, option=None, widget=None, returnData=None):
        if hint == QStyle.StyleHint.SH_ToolTip_WakeUpDelay:
            return M["tooltip-delay-ms"]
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
        pe, state = QStyle.PrimitiveElement, QStyle.StateFlag
        if element in (pe.PE_IndicatorSpinUp, pe.PE_IndicatorSpinDown):
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setBrush(
                QColor(
                    C[
                        "text"
                        if option.state & state.State_Enabled
                        else "disabled"
                    ]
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
            return
        if element not in (pe.PE_IndicatorCheckBox, pe.PE_IndicatorRadioButton):
            return super().drawPrimitive(element, option, painter, widget)
        if isinstance(widget, QRadioButton) and isinstance(
            widget.parentWidget(), Options
        ):
            return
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
            painter.drawRoundedRect(
                rect, S["radius-control"], S["radius-control"]
            )
            if marked:
                painter.translate(rect.center())
                painter.setPen(QPen(QColor(C["on-accent"]), S["mark-line"]))
                if option.state & state.State_NoChange:
                    painter.drawLine(-4, 0, 4, 0)
                else:
                    tick = QPolygonF(
                        [QPointF(-4, 0), QPointF(-1, 3), QPointF(4, -3)]
                    )
                    painter.drawPolyline(tick)
        painter.restore()


class _Theme(QObject):
    changed = Signal()

    def __init__(self, app: QApplication) -> None:
        super().__init__(app)
        self.app = app
        self.mode = "system"
        self.scheme = ""
        self.hints = app.styleHints()
        self.hints.colorSchemeChanged.connect(self.refresh)
        for path in sorted((_BASE / "fonts").glob("*.ttf")):
            if QFontDatabase.addApplicationFont(str(path)) < 0:
                raise RuntimeError(f"Cannot load {path.name}")
        app.setStyle(_Style("Fusion"))
        font = QFont()
        font.setFamilies(_FONTS["ui"])
        font.setPixelSize(T["body"])
        app.setFont(font)

    def refresh(self, color_scheme=None) -> None:
        scheme = self.mode
        if scheme == "system":
            if color_scheme is None:
                color_scheme = self.hints.colorScheme()
            scheme = "light" if color_scheme == Qt.ColorScheme.Light else "dark"
        if scheme == self.scheme:
            return
        self.scheme = scheme
        C.update(_colors(scheme))
        _BADGES.clear()
        palette, role = QPalette(), QPalette.ColorRole
        words = (
            role.Text,
            role.WindowText,
            role.ButtonText,
            role.ToolTipText,
            role.BrightText,
        )
        for roles, name in (
            ((role.Window,), "window"),
            ((role.Base, role.ToolTipBase), "panel"),
            ((role.Button,), "button"),
            ((role.AlternateBase,), "chrome"),
            (words, "text"),
            ((role.Highlight,), "selection"),
            ((role.HighlightedText,), "on-selection"),
            ((role.PlaceholderText,), "muted"),
            ((role.Link, role.LinkVisited, role.Accent), "accent"),
        ):
            for one in roles:
                palette.setColor(one, QColor(C[name]))
        for one in (role.Text, role.WindowText, role.ButtonText):
            palette.setColor(
                QPalette.ColorGroup.Disabled, one, QColor(C["disabled"])
            )
        self.app.setPalette(palette)
        self.app.setStyleSheet(_sheet())
        self.changed.emit()


def _theme(app: QApplication) -> _Theme:
    if not hasattr(app, "_bear_theme"):
        app._bear_theme = _Theme(app)
    return app._bear_theme


def changed(app: QApplication):
    """Connect a no-argument slot for icons or highlighting outside the
    stylesheet."""
    return _theme(app).changed


def apply(app: QApplication, mode: str = "system") -> None:
    """Select light, dark or live system colours without recreating the
    window."""
    theme = _theme(app)
    theme.mode = mode if mode in ("dark", "light") else "system"
    theme.refresh()


def app_icon() -> QIcon:
    icons = _BASE / "icons"
    if sys.platform == "win32":
        return QIcon(str(icons / "bear-harness.ico"))
    vector = QIcon(str(icons / "bear-harness.svg"))
    if vector.isNull():
        return QIcon(str(icons / "bear-harness-256.png"))
    return vector


def code_font() -> QFont:
    font = QFont()
    font.setFamilies(_FONTS["mono"])
    font.setPixelSize(T["body"])
    return font


def refresh_state(widget: QWidget, state: str) -> None:
    if widget.property("state") != state:
        widget.setProperty("state", state)
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()


def _label_style(
    out: QLabel, dim: bool, heading: bool, strong: bool = False
) -> None:
    out.setTextFormat(Qt.TextFormat.PlainText)
    out.setProperty("dim", dim)
    out.setProperty("strong", strong)
    out.setProperty("heading", heading)
    if heading:
        font = out.font()
        font.setCapitalization(QFont.Capitalization.AllUppercase)
        font.setLetterSpacing(
            QFont.SpacingType.AbsoluteSpacing, T["heading-spacing"]
        )
        font.setPixelSize(T["small"])
        out.setFont(font)


def label(
    text: str = "",
    *,
    dim: bool = False,
    strong: bool = False,
    heading: bool = False,
) -> QLabel:
    """Treat names and messages supplied by files or websites as plain text."""
    out = QLabel(text)
    _label_style(out, dim, heading, strong)
    return out


class Elided(QLabel):
    """Keep the full name available for the tooltip and accessibility."""

    def __init__(
        self,
        text: str = "",
        *,
        filename: bool = False,
        dim: bool = False,
        heading: bool = False,
    ) -> None:
        super().__init__()
        _label_style(self, dim, heading)
        self.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self._mode = (
            Qt.TextElideMode.ElideMiddle
            if filename
            else Qt.TextElideMode.ElideRight
        )
        if filename:
            self.setFont(code_font())
            self.setProperty("filename", True)
        self.setText(text)

    def setText(self, text: str) -> None:
        self._full = text
        self.setAccessibleName(text)
        self._fit()

    def text(self) -> str:
        return self._full

    def _fit(self) -> None:
        display = self.fontMetrics().elidedText(
            self._full, self._mode, self.contentsRect().width()
        )
        super().setText(display)
        self.setToolTip(
            html.escape(self._full) if display != self._full else ""
        )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()


elided = Elided


def button(
    text: str, on_click=None, *, primary: bool = False, toggle: bool = False
) -> QPushButton:
    out = QPushButton(text)
    out.setProperty("primary", primary)
    out.setAutoDefault(False)
    out.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    if toggle:
        out.setProperty("toggle", True)
        out.setCheckable(True)
        out.setAccessibleName(text)
        checked = f"✓ {text}"
        # Keep the neighbouring buttons in place when the check mark appears.
        padding = 2 * (S["button-pad-x"] + S["line"])
        out.setMinimumWidth(
            out.fontMetrics().horizontalAdvance(checked) + padding
        )
        out.toggled.connect(lambda on: out.setText(checked if on else text))
    if on_click:
        out.clicked.connect(lambda *_: on_click())
    return out


def close_button(on_click, tip: str = "Close") -> QToolButton:
    out = QToolButton(
        objectName="close", text="✕", toolTip=tip, accessibleName=tip
    )
    out.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    out.clicked.connect(lambda *_: on_click())
    return out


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


def panel(name: str, layout) -> QFrame:
    out = QFrame(objectName=name)
    out.setLayout(layout)
    if name in ("views", "status"):
        out.setFixedHeight(
            S[{"views": "views-bar", "status": "status-bar"}[name]]
        )
    return out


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
        if previous := self.focusProxy():
            previous.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        item.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setFocusProxy(item)
        self._animation.stop()
        hints = QApplication.styleHints()
        accessibility = getattr(hints, "accessibility", lambda: None)()
        if hasattr(accessibility, "motionPreference"):
            animate = (
                animate
                and accessibility.motionPreference().name != "ReducedMotion"
            )
        if (
            animate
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


class Dot(QWidget):
    """A status light beside a text description."""

    def __init__(self, color: str = "dim") -> None:
        super().__init__()
        self.color = color
        self.setFixedSize(T["small"], T["small"])

    def set(self, color: str) -> None:
        self.color = color
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(C[self.color]))
        pad = S["gap-tight"]
        painter.drawEllipse(self.rect().adjusted(pad, pad, -pad, -pad))


class Combo(QComboBox):
    """A compact selector with a single-line, elided value."""

    def __init__(
        self, elide: Qt.TextElideMode = Qt.TextElideMode.ElideRight
    ) -> None:
        super().__init__()
        self.elide = elide
        self.setMinimumContentsLength(12)
        self.setMaxVisibleItems(20)
        self.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.view().setTextElideMode(elide)
        self.view().setMouseTracking(True)

    def showPopup(self) -> None:
        wanted = self.view().sizeHintForColumn(0) + S["menu-row"]
        self.view().setMinimumWidth(
            min(max(wanted, self.width()), S["page-fit"])
        )
        super().showPopup()

    def _display(self) -> str:
        text = self.currentText() or self.placeholderText()
        available = (
            self.width() - S["list-row"] - 2 * (S["line"] + S["field-pad"])
        )
        return self.fontMetrics().elidedText(text, self.elide, available)

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.ToolTip and not self.toolTip():
            full = self.currentText() or self.placeholderText()
            if self._display() != full:
                QToolTip.showText(event.globalPos(), html.escape(full), self)
                return True
        return super().event(event)

    def paintEvent(self, _event) -> None:
        painter, option = QStylePainter(self), QStyleOptionComboBox()
        self.initStyleOption(option)
        option.currentText = self._display()
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(
            QPen(
                QColor(C["muted" if self.isEnabled() else "disabled"]),
                S["icon-line"],
            )
        )
        x, y = self.width() - S["list-row"] / 2, self.height() / 2
        painter.drawPolyline(
            QPolygonF(
                [
                    QPointF(x - 4, y - 2),
                    QPointF(x, y + 2),
                    QPointF(x + 4, y - 2),
                ]
            )
        )


def badge(suffix: str, language: str) -> QIcon:
    """A monochrome file extension chip. Keep language colours in the editor."""
    text = suffix.lstrip(".").upper()[:4]
    if text not in _BADGES:
        badge_icon = QIcon()
        for mode, token in (
            (QIcon.Mode.Normal, "muted"),
            (QIcon.Mode.Selected, "on-selection"),
        ):
            w, h = S["rail"], S["icon"]
            pixmap = QPixmap(w * 2, h * 2)
            pixmap.setDevicePixelRatio(2)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QColor(C[token]))
            painter.drawRoundedRect(
                QRectF(0.5, 0.5, w - 1, h - 1), h / 2, h / 2
            )
            font = code_font()
            font.setPixelSize(T["small"])
            font.setWeight(QFont.Weight.DemiBold)
            painter.setFont(font)
            painter.drawText(
                0, 0, w, h, Qt.AlignmentFlag.AlignCenter, text or "-"
            )
            painter.end()
            badge_icon.addPixmap(pixmap, mode)
        _BADGES[text] = badge_icon
    return _BADGES[text]
