"""Verify the shared controls with the real Qt style and application fonts."""

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QFontInfo, QPalette
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QLabel,
    QLineEdit,
    QListWidget,
    QMenu,
    QStyle,
    QTabBar,
    QToolButton,
    QVBoxLayout,
)

from bear_harness import theme
from bear_harness.theme import C, M, S, T


@pytest.fixture
def app():
    app = QApplication.instance() or QApplication([])
    theme.apply(app, "dark")
    yield app
    theme.apply(app)
    app.processEvents()


def test_fonts_and_palette_follow_the_guide(app):
    assert QFontInfo(app.font()).family() == "Inter"
    assert QFontInfo(theme.code_font()).family() == "JetBrains Mono NL"
    assert app.font().pixelSize() == theme.code_font().pixelSize() == T["body"]
    for family in ("Inter", "JetBrainsMonoNL"):
        license_path = (
            Path(theme.__file__).parent / "fonts" / f"{family}-OFL.txt"
        )
        assert "SIL OPEN FONT LICENSE" in license_path.read_text(
            encoding="utf-8"
        )


def test_palette_follows_settings_and_system(app):
    spy = QSignalSpy(theme.changed(app))
    for mode in ("light", "dark"):
        theme.apply(app, mode)
        assert theme.TOKENS["colors"][mode].items() <= C.items()
        assert theme.TOKENS["code"][mode].items() <= C.items()
        assert (
            app.palette().color(QPalette.ColorRole.Highlight).name()
            == C["selection"]
        )
        assert (
            app.palette().color(QPalette.ColorRole.HighlightedText).name()
            == C["on-selection"]
        )
        theme.apply(app, mode)
    assert spy.count() == 2
    theme.apply(app, "system")
    app.styleHints().colorSchemeChanged.emit(Qt.ColorScheme.Light)
    assert C["panel"] == theme.TOKENS["colors"]["light"]["panel"]
    app.styleHints().colorSchemeChanged.emit(Qt.ColorScheme.Dark)
    assert C["panel"] == theme.TOKENS["colors"]["dark"]["panel"]
    theme.apply(app, "light")
    app.styleHints().colorSchemeChanged.emit(Qt.ColorScheme.Dark)
    assert C["panel"] == theme.TOKENS["colors"]["light"]["panel"]


def test_option_group_has_one_tab_stop_and_full_labels(app):
    frame = QFrame()
    choices = theme.Options(["System", "Light", "Dark"], name="Theme")
    field = QLineEdit()
    name = theme.elided(
        "a_very_long_subdirectory_name/rtl/project/top.vhd", filename=True
    )
    frame.setLayout(theme.row(choices, field, name))
    name.setFixedWidth(100)
    frame.show()
    try:
        choices.setCurrentText("Light")
        choices.setFocus()
        app.processEvents()
        spy = QSignalSpy(choices.currentIndexChanged)
        QTest.keyClick(choices.focusProxy(), Qt.Key.Key_Right)
        assert choices.currentText() == "Dark" and spy.count() == 1
        QTest.keyClick(choices.focusProxy(), Qt.Key.Key_Tab)
        assert field.hasFocus()
        assert QLabel.text(name).endswith("vhd") and "…" in QLabel.text(name)
        assert name.accessibleName() == name.text() == name.toolTip()
    finally:
        frame.close()


def test_bar_toggle_keeps_its_width_and_result_text_is_readable(app):
    toggle = theme.button("Outlines", toggle=True)
    copy = theme.button("Copy", primary=True)
    strip = theme.panel("strip", theme.row(toggle, copy, None))
    strip.resize(S["side-panel"], S["bar-button"] + S["gap"])
    strip.show()
    try:
        for mode in ("dark", "light"):
            theme.apply(app, mode)
            app.processEvents()
            width = toggle.width()
            for expected in ("✓ Outlines", "Outlines"):
                QTest.keyClick(toggle, Qt.Key.Key_Space)
                app.processEvents()
                assert toggle.text() == expected
                assert toggle.width() == width
            for state in ("pass", "fail", "warn"):
                theme.refresh_state(copy, state)
                assert (
                    copy.palette().buttonText().color().name() == C["on-state"]
                )
                assert copy.palette().button().color().name() == C[state]
    finally:
        strip.close()


def test_control_sizes_and_live_recoloring(app):
    frame = QFrame()
    layout = QVBoxLayout(frame)
    view = QToolButton(text="Code", checkable=True, checked=True)
    bar = theme.panel("views", theme.row(view, None))
    tabs = QTabBar(objectName="maintabs")
    tabs.addTab("top.vhd")
    commands = QMenu(frame)
    action = commands.addAction("New file…")
    files = QListWidget()
    files.addItems(["Code", "Browser"])
    files.setCurrentRow(0)
    for widget in (bar, tabs, files):
        layout.addWidget(widget)
    frame.show()
    try:
        for mode in ("dark", "light"):
            theme.apply(app, mode)
            app.processEvents()
            assert bar.height() == S["views-bar"]
            assert tabs.height() == S["tab-row"]
            assert commands.actionGeometry(action).height() == S["menu-row"]
            assert files.visualItemRect(files.item(1)).y() == S["list-row"]
            _check_accent(view, tabs)
        assert (
            app.style().styleHint(QStyle.StyleHint.SH_ToolTip_WakeUpDelay)
            == M["tooltip-delay-ms"]
        )
    finally:
        frame.close()


def _check_accent(view, tabs):
    for widget, edge in ((view, "bottom"), (tabs, "top")):
        image = widget.grab().toImage()
        y = image.height() - 1 if edge == "bottom" else 0
        assert image.pixelColor(image.width() // 2, y).name() == C["accent"]
