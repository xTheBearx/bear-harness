"""What the answers of an API agent cost."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .api_service import ApiSetup

# Dollars for a million tokens: read, answered, read from the cache, written
# to it. From Anthropic's price list, as it stood in December 2026.
PRICES = {
    "claude-fable-5": (10, 50, 1, 12.5),
    "claude-fable-5-1": (10, 50, 0.25, 12.5),
    "claude-fable-5-2": (8, 40, 0.2, 10),
    "claude-mythos-5": (10, 50, 1, 12.5),
    "claude-mythos-5-1": (10, 50, 0.25, 12.5),
    "claude-mythos-5-2": (8, 40, 0.2, 10),
    "claude-opus-4-5": (5, 25, 0.5, 6.25),
    "claude-opus-4-6": (5, 25, 0.5, 6.25),
    "claude-opus-4-7": (5, 25, 0.5, 6.25),
    "claude-opus-4-8": (5, 25, 0.5, 6.25),
    "claude-opus-5": (5, 25, 0.5, 6.25),
    "claude-opus-5-5": (4, 20, 0.2, 5),
    "claude-opus-5-6": (4, 20, 0.2, 5),
    "claude-sonnet-4-5": (3, 15, 0.3, 3.75),
    "claude-sonnet-4-6": (3, 15, 0.3, 3.75),
    "claude-sonnet-5": (2, 10, 0.2, 2.5),
    "claude-sonnet-5-5": (2, 10, 0.1, 2.5),
    "claude-sonnet-5-6": (2, 10, 0.1, 2.5),
    "claude-haiku-4-5": (1, 5, 0.1, 1.25),
    "claude-haiku-5-5": (0.1, 0.5, 0.01, 0.125),
}
# Five times the price once the whole request is longer than this.
LONG = {"claude-haiku-5-5": 100_000}


@dataclass
class Usage:
    """The tokens of one request."""

    fresh: int = 0  # read at the full price
    answered: int = 0
    cached: int = 0  # read from the cache
    written: int = 0  # written to the cache
    sure: bool = True  # False if the answer stopped before it was counted


def listed(setup: ApiSetup) -> bool:
    """Whether the price is known without asking the user."""
    return setup.local or _prices(setup) is not None


def is_free(setup: ApiSetup) -> bool:
    return setup.local or setup.price_in == setup.price_out == 0


def _prices(setup: ApiSetup) -> tuple | None:
    if setup.provider != "anthropic":
        return None
    name = re.sub(r"-\d{8}$", "", setup.model)  # a dated model
    return PRICES.get(name)


def cost(setup: ApiSetup, usage: Usage) -> float | None:
    """Dollars for a request. None if the price is not known."""
    if setup.local:
        return 0.0
    counts = (usage.fresh, usage.answered, usage.cached, usage.written)
    if prices := _prices(setup):
        read = usage.fresh + usage.cached + usage.written
        name = re.sub(r"-\d{8}$", "", setup.model)
        times = 5 if read > LONG.get(name, read) else 1
        total = sum(n * p for n, p in zip(counts, prices, strict=True))
        return total * times / 1e6
    if setup.price_in is None or setup.price_out is None:
        return None
    # The user gave one price for reading, so the cache counts in full.
    read = usage.fresh + usage.cached + usage.written
    return (read * setup.price_in + usage.answered * setup.price_out) / 1e6
