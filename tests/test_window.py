"""Main window prerequisites and startup behavior."""

import subprocess
import sys

import pytest
from PySide6.QtWidgets import QApplication, QLabel

from bear_harness import window as window_module
from bear_harness.browser_pane import PageBar
from bear_harness.sites import Site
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


def test_browser_bar_keeps_address_full_width_when_selectors_wrap(app):
    groups = [row(QLabel("Group")) for _ in range(3)]
    bar = PageBar(groups, 1)
    widths = [part.minimumSizeHint().width() for part in bar.parts]
    two = max(widths[0] + widths[2], widths[1]) + 3 * S["gap"]
    bar.arrange(two)
    assert bar.columns == 2
    positions = [
        bar.grid.getItemPosition(bar.grid.indexOf(part)) for part in bar.parts
    ]
    assert positions == [(0, 0, 1, 1), (1, 0, 1, 2), (0, 1, 1, 1)]
    bar.arrange(two - 1)
    assert bar.columns == 1
    bar.arrange(sum(widths) + 4 * S["gap"])
    assert bar.columns == 3
    assert bar.grid.count() == 3
    bar.close()


def test_status_bar_never_strands_one_of_four_groups(app):
    bar = PageBar([row(QLabel("Status")) for _ in range(4)], 3)
    width = bar.parts[0].minimumSizeHint().width()
    bar.arrange(3 * width + 4 * S["gap"])
    assert bar.columns == 2
    bar.arrange(4 * width + 5 * S["gap"])
    assert bar.columns == 4
    bar.close()
