"""Qt application, temporary HDL project and browser window factory."""

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QLayout

from bear_harness.frames import Dressed, Framed
from bear_harness.sites import Site
from bear_harness.theme import apply
from bear_harness.window import MainWindow

from .outside import Stage
from .support import allow, edit, idle, spin, until
from .test_api_agents import add


@pytest.fixture(scope="session")
def app():
    app = QApplication.instance() or QApplication([])
    apply(app)
    return app


WRONG: list[str] = []


def _look_at_size(kind):
    """Windows makes another size of one that is too low for the words in it,
    and complains in the console. Linux takes it, so it is looked for here."""

    def resizeEvent(window, event) -> None:
        size = event.size()
        made = QLayout.closestAcceptableSize(window, size)
        # Qt also tells the size it has, when words changed just now.
        if made != size and event.oldSize() != size:
            WRONG.append(
                f"{window.windowTitle()}: {size.toTuple()}, but Windows makes "
                f"it {made.toTuple()}"
            )
        super(kind, window).resizeEvent(event)

    return resizeEvent


for kind in (Framed, Dressed):
    kind.resizeEvent = _look_at_size(kind)


@pytest.fixture(autouse=True)
def sizes():
    """No window may ask for a size that it cannot have."""
    WRONG.clear()
    yield WRONG
    assert WRONG == []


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


@pytest.fixture
def coder(make, api):
    """An agent that has its own copy from its next request on."""
    w = make()
    page = add(w, "coder")
    w.set_own_copy(page.agent, True)
    return w, page


@pytest.fixture
def changed(coder, api):
    """The same, once it changed a file there."""
    w, page = coder
    api.replies += [edit(), "I changed my copy."]
    until(lambda: w.assistant.send_button.isEnabled())
    w.send("Invert q")
    allow(w, page)
    idle(w)
    until(lambda: w.copy_news(page.agent))
    return w, page


@pytest.fixture
def stage(tmp_path, monkeypatch):
    stage = Stage(tmp_path / "stage")
    monkeypatch.setenv("FAKE_AGENT", str(stage.folder))
    return stage
