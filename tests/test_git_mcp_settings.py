"""The Settings shortcut adds a local server scoped to the active project."""

import asyncio
import json
import shutil
import subprocess
import sys
import time

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bear_harness.backend import Backend
from bear_harness.dialogs import Settings
from bear_harness.sites import load_site


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def settings(app):
    dialog = Settings(None, load_site("duck"))
    dialog.show()
    dialog.search.setText("git")
    assert dialog.git_add.isVisible()
    yield dialog
    dialog.close()


def wait_for(check, timeout=20):
    end = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < end, (
            "Timed out waiting for the Git MCP server"
        )
        QTest.qWait(20)
        time.sleep(0.005)


def test_add_git_read_only_default_preserves_servers_and_supports_undo(
    settings,
):
    before = (
        '{"other":42,"mcpServers":{"files":{"command":"files","args":["a b"]}}}'
    )
    settings.mcp.setPlainText(before)
    settings.git_add.click()
    result = json.loads(settings.mcp.toPlainText())
    entry = result["mcpServers"].pop("git")
    assert entry == {
        "command": sys.executable,
        "args": ["-I", "-m", "bear_harness.git_mcp"],
    }
    assert result == json.loads(before)
    assert not settings.git_add.isEnabled()
    settings.mcp.undo()
    assert settings.mcp.toPlainText() == before and settings.git_add.isEnabled()
    settings.reject()
    assert not settings.mcp_file.exists()


def test_git_write_warning_and_reverting_to_read_only(settings):
    settings.git_access.setCurrentIndex(1)
    assert "push" in settings.git_notice.text()
    assert settings.git_notice.property("state") == "warn"
    settings.git_add.click()
    settings.other.click()
    wait_for(lambda: settings.tools_changed)
    config = json.loads(settings.mcp_file.read_text(encoding="utf-8"))
    assert config["mcpServers"]["git"]["args"][-1] == "--allow-write"

    reopened = Settings(None, load_site("duck"))
    assert reopened.git_access.currentIndex() == 1
    reopened.git_access.setCurrentIndex(0)
    assert "--allow-write" not in reopened.mcp.toPlainText()
    assert not reopened.git_notice.property("state")
    reopened.reject()
    assert "--allow-write" in settings.mcp_file.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "entry",
    [
        {"command": "custom", "args": ["--profile", "work"]},
        {
            "command": sys.executable,
            "args": ["-I", "-m", "bear_harness.git_mcp"],
            "cwd": "/demo",
        },
        None,
    ],
)
def test_existing_custom_server_untouched(settings, entry):
    text = json.dumps({"mcpServers": {"git": entry}})
    settings.mcp.setPlainText(text)
    assert (
        not settings.git_add.isEnabled() and not settings.git_access.isEnabled()
    )
    assert "custom" in settings.git_notice.text()
    settings.git_add.click()
    assert settings.mcp.toPlainText() == text


@pytest.mark.parametrize(
    "text",
    [
        "{broken",
        '{"mcpServers":[]}',
        '{"mcpServers":{"custom":{},"custom":{}}}',
    ],
)
def test_add_git_does_not_overwrite_invalid_or_ambiguous_json(settings, text):
    settings.mcp.setPlainText(text)
    settings.git_add.click()
    assert settings.problem.isVisible()
    assert settings.mcp.toPlainText() == text and not settings.mcp_file.exists()


@pytest.mark.skipif(not shutil.which("git"), reason="Git is not installed")
def test_saved_server_follows_project_switch_and_asks_for_approval(
    settings, tmp_path
):
    settings.git_add.click()
    settings.ok.click()
    wait_for(lambda: not settings.isVisible())
    backend = Backend()
    approvals = []

    def approve(question):
        approvals.append(question.title)
        backend.answer(question.id, None)

    backend.asked.connect(approve)
    try:
        for branch in ("first", "second"):
            folder = tmp_path / f"{branch} project"
            folder.mkdir()
            subprocess.run(
                ["git", "init", "-b", branch],
                cwd=folder,
                check=True,
                capture_output=True,
                timeout=10,
            )
            backend.set_project(folder)
            wait_for(
                lambda folder=folder: (
                    backend.agent and backend.agent.project == folder
                )
            )
            assert backend.mcp.connected == 1 and len(backend.mcp.tools) == 9
            call = backend.mcp.call("mcp:git:git_status", {})
            result = asyncio.run_coroutine_threadsafe(call, backend.loop)
            wait_for(result.done)
            status = json.loads(result.result())
            assert status["branch"] == branch
        assert approvals == ["Call mcp:git:git_status?"] * 2
    finally:
        backend.close()
        assert backend.wait_closed(timeout=10)
