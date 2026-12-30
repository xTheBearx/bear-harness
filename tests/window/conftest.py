"""Qt application, temporary HDL project and browser window factory."""

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication

from bear_harness.sites import Site
from bear_harness.theme import apply
from bear_harness.window import MainWindow

from .support import spin


@pytest.fixture(scope="session")
def app():
    app = QApplication.instance() or QApplication([])
    apply(app)
    return app


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "a.vhd").write_bytes(b"begin\r\n  q <= d;\r\nend;\r\n")
    return root


@pytest.fixture
def make(app, server, project):
    windows = []

    def build(path="", **settings):
        settings = {
            "submit": "auto",
            "min_delay": 0,
            "stable_seconds": 0.6,
            "busy": "#stop",
            "reply_timeout": 8,
        } | settings
        Site(name="fake", url=server.url + path, **settings).save()
        w = MainWindow(project)
        w.show()
        w.open_site("fake")
        windows.append(w)
        return w

    yield build
    for w in windows:
        for editor in w.editor.editors():
            editor.document().setModified(False)
        w.close()
        w.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    spin(0.1)
