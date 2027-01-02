"""Space out the automatic messages that all chats send to one website."""

from __future__ import annotations

import time

_free: dict[str, float] = {}  # site name -> when it may get the next message


def reserve(site) -> float:
    """Take the next free moment. Returns the seconds until then."""
    now = time.monotonic()
    start = max(now, _free.get(site.name, now))
    _free[site.name] = start + site.min_delay
    return start - now


def sent(site) -> None:
    """A message went out just now."""
    later = time.monotonic() + site.min_delay
    _free[site.name] = max(later, _free.get(site.name, later))
