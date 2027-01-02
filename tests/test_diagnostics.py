"""The log on disk holds kinds and places, and nothing of the user's."""

import sys

import pytest

from bear_harness import diagnostics as module
from bear_harness.diagnostics import Diagnostics, folder
from bear_harness.record import Log
from bear_harness.sites import home
from bear_harness.updates import parts


@pytest.fixture(autouse=True)
def own_home(tmp_path, monkeypatch):
    monkeypatch.setenv("BEAR_HARNESS_HOME", str(tmp_path / "home"))


def words():
    lines = (folder() / "log.txt").read_text("utf-8").splitlines()
    return [line.split(" ", 2)[2] for line in lines]


def test_it_keeps_kinds_and_where_it_failed():
    log, diagnostics = Log(), Diagnostics()
    log.heard.append(diagnostics.did)
    log.note("chat", "nothing is written before it begins")
    assert not folder().exists() and folder().parent == home()
    diagnostics.begin("1.2.3")
    log.note("tool", "read secret-plan.vhd", "https://example.com/?key=abc")
    log.note("tool", "read other.vhd")
    try:
        parts("/home/hal/secret-plan.vhd")
    except ValueError:
        kind, _, trace = sys.exc_info()
        diagnostics.failed(kind, trace)
    diagnostics.end()
    start, tool, failure, end = words()
    assert start == f"opened 1.2.3 on {sys.platform}"
    assert (tool, end) == ("tool", "closed")
    assert failure.startswith("failure ValueError at updates:")
    assert "secret" not in failure and "/" not in failure


def test_the_next_start_says_if_the_last_one_broke_off():
    first = Diagnostics()
    first.begin("1")
    first.did("sign-in")
    second = Diagnostics()
    second.begin("1")
    assert "stopped without an end" in words()[-1]
    assert words()[-1].endswith("Last: sign-in")
    second.end()
    third = Diagnostics()
    third.begin("1")
    assert words()[-1].startswith("opened")


def test_two_files_of_one_size_at_most(monkeypatch):
    monkeypatch.setattr(module, "LARGEST", 6000)
    diagnostics = Diagnostics()
    diagnostics.begin("1")
    for number in range(600):
        diagnostics.did(f"kind{number}")
    sizes = {p.name: p.stat().st_size for p in folder().iterdir()}
    assert set(sizes) == {"log.txt", "log-before.txt"}
    assert max(sizes.values()) <= 6000


def test_a_disk_that_cannot_be_written_stops_nothing():
    home().mkdir(parents=True)
    folder().write_text("in the way")
    diagnostics = Diagnostics()
    diagnostics.begin("1")
    diagnostics.did("tool")
    diagnostics.end()
