"""Main window prerequisites and startup behavior."""

import subprocess
import sys

import pytest
from PySide6.QtWidgets import QApplication, QLabel

from bear_harness import window as window_module
from bear_harness.browser_pane import BrowserPane, PageBar
from bear_harness.sites import Site
from bear_harness.tabs import Tabs
from bear_harness.theme import S, app_icon, apply, row


@pytest.fixture(scope="session")
def app():
    app = QApplication.instance() or QApplication([])
    apply(app)
    return app


def test_launch_message_and_icon(app):
    done = subprocess.run(
        [
            sys.executable,
            "-c",
            "import bear_harness.app as a, sys; "
            "sys.modules['PySide6.QtWidgets'] = None; a.main()",
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert (
        done.stdout == "Launching Bear Harness...\n"
    )  # printed before Qt starts loading
    assert not app_icon().pixmap(32, 32).toImage().allGray()


def test_setup_problem_prioritizes_missing_project_then_site(project):
    site = Site(name="fake", url="https://chat.example")
    problem = window_module.setup_problem
    assert problem(None, None, None) == "Choose a project folder first."
    assert problem(project, None, None) == "Choose a website first."
    assert problem(project, site, None) == "Waiting for the website."
    login = {"host": "login.microsoftonline.com", "on_site": False}
    assert "Separate Edge" in problem(project, site, login)
    site.open_in = "edge"
    assert "Separate Edge" not in problem(project, site, login)
    active = {"on_site": True, "input": "missing"}
    assert "message box" in problem(project, site, active)
    active["input"] = "found"
    assert problem(project, site, active) == ""


def test_browser_bar_wraps_into_two_rows_with_room_for_the_address(app):
    pane = BrowserPane(Tabs())
    bar = pane.address_bar
    bar.arrange(S["page-fit"] - S["side-panel-media"])  # smallest window
    assert bar.columns == 2
    rows = [
        bar.grid.getItemPosition(bar.grid.indexOf(part))[:2]
        for part in bar.parts
    ]
    assert rows == [(0, 0), (0, 1), (1, 0), (1, 1)]
    assert bar.grid.columnStretch(1) and not bar.grid.columnStretch(0)
    assert pane.address.minimumWidth() >= S["card-min"] - S["rail"]
    bar.arrange(4 * S["page-fit"])
    assert bar.columns == 4
    pane.profiles.dispose()
    pane.close()


def test_status_bar_never_strands_one_of_four_groups(app):
    bar = PageBar([row(QLabel("Status")) for _ in range(4)], 3)
    width = bar.parts[0].minimumSizeHint().width()
    bar.arrange(3 * width + 4 * S["gap"])
    assert bar.columns == 2
    bar.arrange(4 * width + 5 * S["gap"])
    assert bar.columns == 4
    bar.close()
