"""Error paths should leave the project usable and previous file contents
intact."""

import asyncio
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from conftest import FakeUI

from bear_harness import file_io, tools
from bear_harness.backend import Backend
from bear_harness.mcp_client import McpTools


@pytest.mark.parametrize(
    "contents", [b'{"mcpServers": []}', b'{"mcpServers": null}', b"[]", b"\xff"]
)
async def test_bad_mcp_config_keeps_builtin_tools_available(tmp_path, contents):
    config = tmp_path / "mcp.json"
    config.write_bytes(contents)
    ui = FakeUI()
    async with McpTools(config, tmp_path, ui) as mcp:
        assert not mcp.connected and not mcp.tools
    assert "not a valid MCP config" in ui.output


def test_mcp_start_failure_releases_project_lock(tmp_path, monkeypatch):
    backend = Backend()
    monkeypatch.setattr(backend, "_find_hcomp", lambda: (None, "", ""))

    def setup():
        work = asyncio.wait_for(backend._set_project(tmp_path), timeout=2)
        asyncio.run_coroutine_threadsafe(work, backend.loop).result(timeout=4)

    try:
        setup()
        assert backend.workspace is not None
        with monkeypatch.context() as patch:
            patch.setattr(
                McpTools,
                "__aenter__",
                AsyncMock(side_effect=OSError("setup failed")),
            )
            with pytest.raises(OSError, match="setup failed"):
                setup()
        assert not backend.changing.locked() and backend.workspace is None
        setup()
        assert backend.workspace is not None
    finally:
        backend.close()
        assert backend.wait_closed(timeout=3)


async def test_ambiguous_whitespace_cannot_change_unrelated_lines(tmp_path):
    source = (
        'def work():\n    x = "a b"\n    print(x)\n    x = "a  b"\n    '
        "print(x)\n"
    )
    path = tmp_path / "work.py"
    path.write_text(source)
    project = tools.ProjectTools(tmp_path, FakeUI())
    old = source.replace('"a  b"', '"a b"')
    with pytest.raises(tools.ToolError, match="must occur exactly once"):
        await project.edit_file(
            path.name, old, old.replace("work()", "compute()")
        )
    assert path.read_text() == source
    assert not project.take_changes()


@pytest.mark.skipif(os.name == "nt", reason="POSIX process groups")
@pytest.mark.parametrize("cancel", [False, True])
async def test_stop_still_cleans_up_when_shell_exited_and_output_is_open(
    tmp_path, monkeypatch, cancel
):
    reading = asyncio.Event()

    async def read(_size):
        reading.set()
        await asyncio.Event().wait()

    # The shell exited, but a child still holds stdout open.
    proc = SimpleNamespace(returncode=0, stdout=SimpleNamespace(read=read))
    stop = AsyncMock()
    monkeypatch.setattr(
        asyncio, "create_subprocess_shell", AsyncMock(return_value=proc)
    )
    monkeypatch.setattr(tools, "_kill_tree", stop)
    if cancel:
        running = asyncio.create_task(
            tools.run_shell("test", tmp_path, timeout=10)
        )
        await asyncio.wait_for(reading.wait(), timeout=2)
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running
    else:
        with pytest.raises(tools.ToolError, match="Stopped"):
            await tools.run_shell("test", tmp_path, timeout=0.01)
    stop.assert_awaited_once_with(proc)


async def test_failed_assistant_write_and_undo_leave_original_intact(
    tmp_path, monkeypatch
):
    path = tmp_path / "test.txt"
    path.write_bytes(b"first\n")
    project = tools.ProjectTools(tmp_path, FakeUI([None, None]))
    await project.write_file(path.name, "second")
    (change,) = project.take_changes()

    class ShortWrite(file_io.QSaveFile):
        def write(self, data):
            return super().write(data[:1])

    monkeypatch.setattr(file_io, "QSaveFile", ShortWrite)
    with pytest.raises(OSError):
        await project.write_file(path.name, "third")
    assert not project.take_changes() and path.read_bytes() == b"second\n"
    with pytest.raises(OSError):
        change.switch()
    assert not change.undone and path.read_bytes() == b"second\n"
