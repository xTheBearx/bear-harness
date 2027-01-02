"""Chats with one website share the pause between automatic messages."""

from types import SimpleNamespace

from bear_harness import pace


def test_messages_to_one_site_line_up(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(pace.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(pace, "_free", {})
    site = SimpleNamespace(name="one", min_delay=2)
    other = SimpleNamespace(name="two", min_delay=2)
    assert pace.reserve(site) == 0
    assert pace.reserve(site) == 2  # a second chat, at the same moment
    assert pace.reserve(other) == 0
    now[0] = 103
    assert pace.reserve(site) == 1
    now[0] = 110
    pace.sent(site)  # typing took long
    now[0] = 111
    assert pace.reserve(site) == 1
