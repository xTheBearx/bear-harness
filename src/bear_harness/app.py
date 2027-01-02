"""Command-line startup and Qt lifetime."""

from __future__ import annotations

import argparse
import os
import sys
import traceback
from pathlib import Path

# Qt takes a moment to load, so it is imported only after the launch message
# is printed.


def browser_flags() -> str:
    """Allow Windows sign-in (Kerberos/NTLM) to the hosts the user listed for
    each site."""
    from .sites import SiteError, load_site, site_names

    servers = []
    for name in site_names():
        try:
            servers.append(load_site(name).auth_servers)
        except SiteError:
            pass  # the window reports a broken site file when it is opened
    listed = ",".join(s for s in servers if s)
    return f"--auth-server-allowlist={listed}" if listed else ""


def show_crash(kind, value, trace) -> None:
    from .diagnostics import diagnostics
    from .frames import Notice
    from .record import note

    diagnostics.failed(kind, trace)

    traceback.print_exception(kind, value, trace)
    note(
        "error", "".join(traceback.format_tb(trace)) + kind.__name__, str(value)
    )
    text = (
        "✕ Something went wrong in Bear Harness. Save your files, and start it "
        "again if it behaves oddly."
    )
    box = Notice(None, "Unexpected problem", text)
    box.setInformativeText(f"{kind.__name__}: {value}")
    box.setDetailedText("".join(traceback.format_exception(kind, value, trace)))
    box.addButton(box.StandardButton.Close)
    box.exec()


def _configure_desktop() -> None:
    # Qt's browser reads its flags once, when it starts.
    existing = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
    flags = f"{existing} {browser_flags()}".strip()
    if flags:
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = flags
    if sys.platform == "win32":
        import ctypes

        # Without its own id, the taskbar shows Python's icon.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "BearHarness"
        )


def main() -> None:
    parser = argparse.ArgumentParser(prog="bear-harness")
    parser.add_argument(
        "project", nargs="?", type=Path, help="project folder to open"
    )
    args = parser.parse_args()
    print("Launching Bear Harness...", flush=True)

    _configure_desktop()
    sys.exit(_run(args.project))


def _run(project: Path | None) -> int:
    from PySide6.QtWidgets import QApplication

    from .debug import package_version
    from .diagnostics import diagnostics
    from .preferences import theme_mode
    from .record import log
    from .theme import app_icon, apply
    from .window import MainWindow

    app = QApplication(sys.argv[:1])
    app.setApplicationName("Bear Harness")
    app.setWindowIcon(app_icon())
    apply(app, theme_mode())
    sys.excepthook = show_crash
    diagnostics.begin(package_version())
    log.heard.append(diagnostics.did)
    window = MainWindow(project)
    window.show()
    code = app.exec()
    # Finish background cleanup after the window has disappeared.
    window.backend.close()
    window.backend.wait_closed()
    del window
    diagnostics.end()
    return code
