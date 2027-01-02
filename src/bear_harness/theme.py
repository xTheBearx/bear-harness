"""Bear Design application palette and shared controls."""

from __future__ import annotations

import html
import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, Signal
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
    QComboBox,
    QFrame,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyleOptionComboBox,
    QStylePainter,
    QToolButton,
    QToolTip,
    QWidget,
)

from .design import TOKENS
from .theme_style import C as C
from .theme_style import M as M
from .theme_style import Options as Options
from .theme_style import S as S
from .theme_style import T as T
from .theme_style import _colors, _Style
from .theme_style import row as row

_BASE = Path(__file__).parent
_FONTS = TOKENS["fonts"]
_SHEET = (_BASE / "theme.qss").read_text(encoding="utf-8")
_BADGES: dict[str, QIcon] = {}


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
        "ui-family": _FONTS["ui"][0],
        "bar-inner": S["bar-button"] - 2 * S["line"],
        "toggle-radius": S["bar-button"] // 2,
        "bar-focus-inner": S["bar-button"] - 2 * S["focus-line"],
        "bar-focus-pad": S["bar-button-pad"] - inset,
        "tab-inner": S["tab-row"] - S["line"] - S["mark-line"],
        "focus-x": S["button-pad-x"] - inset,
        "focus-y": S["button-pad-y"] - inset,
        "field-focus-pad": S["field-pad"] - inset,
    }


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
        palette = self._palette()
        self.app.setPalette(palette)
        self.app.setStyleSheet(_sheet())
        self.changed.emit()

    def _palette(self):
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
        return palette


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


def explain(control, text: str) -> None:
    """Its tooltip, for as long as it can be used."""
    control.setProperty("ownTip", text)
    if control.isEnabled():
        control.setToolTip(text)


def allow(control, ok: bool, why: str) -> None:
    """Let a control be used, or grey it and say why in its tooltip."""
    own = control.property("ownTip")
    if own is None:
        explain(control, own := control.toolTip())
    control.setEnabled(ok)
    control.setToolTip(own if ok else why)


def group_heading(text: str) -> QLabel:
    """Names a group in a dialog. Only the names of panels are in capitals."""
    out = label(text, heading=True)
    font = out.font()
    font.setCapitalization(QFont.Capitalization.MixedCase)
    out.setFont(font)
    return out


def wrapped(text: str = "", *, dim: bool = True) -> QLabel:
    """Words that may take several lines."""
    out = label(text, dim=dim)
    out.setWordWrap(True)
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

    def show_code(self) -> None:
        """It holds a command, whose end matters as much as its start."""
        self._mode = Qt.TextElideMode.ElideMiddle
        self.setFont(code_font())
        self._fit()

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


def panel(name: str, layout) -> QFrame:
    out = QFrame(objectName=name)
    out.setLayout(layout)
    if name in ("views", "status"):
        out.setFixedHeight(
            S[{"views": "views-bar", "status": "status-bar"}[name]]
        )
    return out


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

    def wheelEvent(self, event) -> None:
        """Turning the wheel over a form scrolls it and changes nothing."""
        event.ignore()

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
        _chevron(self, painter)


class TypedCombo(QComboBox):
    """A field to type in, with what there is to choose from."""

    def __init__(self) -> None:
        super().__init__(editable=True)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        _chevron(self, QPainter(self))


def _chevron(combo: QComboBox, painter: QPainter) -> None:
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    color = QColor(C["muted" if combo.isEnabled() else "disabled"])
    painter.setPen(QPen(color, S["icon-line"]))
    x, y = combo.width() - S["list-row"] / 2, combo.height() / 2
    points = ((x - 4, y - 2), (x, y + 2), (x + 4, y - 2))
    painter.drawPolyline(QPolygonF([QPointF(*point) for point in points]))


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
