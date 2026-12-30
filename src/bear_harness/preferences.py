"""The small set of desktop preferences shared between windows."""

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from .sites import home

MODES = ("system", "light", "dark")


def settings() -> QSettings:
    return QSettings(str(home() / "window.ini"), QSettings.Format.IniFormat)


def theme_mode() -> str:
    mode = settings().value("appearance", "system")
    return mode if mode in MODES else "system"


def set_theme_mode(mode: str) -> None:
    from .theme import apply

    if mode not in MODES:
        raise ValueError("Unknown appearance")
    settings().setValue("appearance", mode)
    apply(QApplication.instance(), mode)
