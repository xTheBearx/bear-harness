"""Exercise Git process boundaries without depending on the installed Git."""

import io
import threading
import time
from unittest.mock import Mock

import pytest

from bear_harness import git_process


def test_explicit_paths_are_literal_without_breaking_stash(monkeypatch):
    monkeypatch.setenv("GIT_LITERAL_PATHSPECS", "0")
    monkeypatch.setenv("GIT_GLOB_PATHSPECS", "1")
    paths = git_process._environment(("add", "--", "file[0]"))
    assert paths["GIT_LITERAL_PATHSPECS"] == "1"
    assert "GIT_GLOB_PATHSPECS" not in paths
    stash = git_process._environment(("stash", "push", "--", "file[0]"))
    assert "GIT_LITERAL_PATHSPECS" not in stash


@pytest.mark.parametrize("cancelled", [True, False])
def test_interruption_while_running_stops_the_process(
    monkeypatch, tmp_path, cancelled
):
    cancel = threading.Event()
    process = Mock(stdout=io.BytesIO(), stderr=io.BytesIO())
    process.poll.return_value = None

    def launch(*args, **kwargs):
        if cancelled:
            cancel.set()
        return process

    stop = Mock()
    monkeypatch.setattr(git_process.subprocess, "Popen", launch)
    monkeypatch.setattr(git_process, "_stop", stop)
    clock = Mock(monotonic=Mock(side_effect=[1, 3]))
    monkeypatch.setattr(git_process, "time", clock)
    message = "cancelled" if cancelled else "timed out"
    with pytest.raises(git_process.GitError, match=message):
        git_process.command(
            tmp_path, ("status",), git_process.Budget(cancel, deadline=2)
        )
    stop.assert_called_once_with(process)


def _noisy_process(*args, **kwargs):
    process = Mock(
        stdout=io.BytesIO(b"data" * 65536),
        stderr=io.BytesIO(b"warning"),
        returncode=1,
    )
    process.poll.return_value = process.returncode
    return process


def test_output_limit_drains_both_pipes_and_exposes_only_accepted_codes(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(git_process.subprocess, "Popen", _noisy_process)
    args = (
        tmp_path,
        ("diff",),
        git_process.Budget(threading.Event(), time.monotonic() + 10),
    )
    with pytest.raises(git_process.GitError, match="warning"):
        git_process.command(*args, git_process.OutputPolicy(limit=4))
    with pytest.raises(git_process.GitError, match="size limit"):
        git_process.command(
            *args, git_process.OutputPolicy(limit=4, accepted=(0, 1))
        )
    result = git_process.command(
        *args,
        git_process.OutputPolicy(
            limit=4, accepted=(0, 1), allow_truncated=True
        ),
    )
    assert result.truncated
    assert result.data == b"data"
    assert result.warning == "warning"
