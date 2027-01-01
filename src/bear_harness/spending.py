"""What each API agent spent today, and the limit that the user can set."""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .record import note
from .sites import home

_lock = threading.RLock()  # the window reads what the background writes


@dataclass
class Spent:
    """The requests of one agent today."""

    dollars: float = 0.0
    sure: bool = True  # False if an answer stopped before it was counted
    unknown: int = 0  # requests without a known price

    def __str__(self) -> str:
        if self.unknown:
            return "not measured"
        if 0 < self.dollars < 0.01:
            return "under $0.01"
        return f"{'' if self.sure else 'about '}${self.dollars:.2f}"


@dataclass
class Spending:
    limit: float = 0.0  # dollars a day for all agents; 0 stands for no limit
    day: str = ""
    agents: dict[str, Spent] = field(default_factory=dict)
    lost: bool = False  # a limit may have been set, but could not be read

    @property
    def total(self) -> Spent:
        """All agents together, as far as it is known."""
        some = self.agents.values()
        return Spent(
            sum(one.dollars for one in some), all(one.sure for one in some)
        )

    @property
    def problem(self) -> str:
        """Why no more paid requests may go out today. Empty if they may."""
        if self.lost:
            return (
                "The file with today's costs and your limit could not be "
                "read, so nothing was sent. There is no limit now. Set one "
                "on the About page of an API agent, or send again to go on."
            )
        if not self.limit or self.total.dollars < self.limit:
            return ""
        return (
            f"The limit for today is reached: {self.total} of "
            f"${self.limit:.2f}. Nothing was sent. Raise the limit on the "
            "About page of an API agent, or go on tomorrow."
        )


def spending_file() -> Path:
    return home() / "spending.json"


def _today() -> str:
    return time.strftime("%Y-%m-%d")


def spending() -> Spending:
    """Today's figures. A new day starts at nothing."""
    with _lock:
        try:
            data = json.loads(spending_file().read_text(encoding="utf-8"))
            agents = {n: Spent(**one) for n, one in data["agents"].items()}
            day, limit = str(data["day"]), float(data.get("limit", 0))
            now = Spending(limit, day, agents, bool(data.get("lost")))
        except FileNotFoundError:
            now = Spending()
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            kind = type(e).__name__
            note("error", f"The spending file is unreadable: {kind}")
            now = Spending(lost=True)
        if now.day != _today():
            now.day, now.agents = _today(), {}
        return now


def _save(now: Spending) -> None:
    path = spending_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_suffix(".new")
    draft.write_text(json.dumps(asdict(now), indent=2), encoding="utf-8")
    os.replace(draft, path)


def spend(name: str, dollars: float | None, sure: bool) -> None:
    """Count a request. Raises OSError if that cannot be saved."""
    with _lock:
        now = spending()
        one = now.agents.setdefault(name, Spent())
        one.dollars += dollars or 0.0
        one.sure &= sure
        one.unknown += dollars is None
        _save(now)


def spending_problem() -> str:
    """Why a paid request may not go out now. Raises OSError."""
    with _lock:
        now = spending()
        problem = now.problem
        if now.lost:
            now.lost = False  # told once
            _save(now)
        return problem


def set_limit(dollars: float) -> None:
    """Stop at so much a day. 0 takes the limit away. Raises OSError."""
    with _lock:
        now = spending()
        now.limit, now.lost = dollars, False
        _save(now)


def rename_spender(old: str, new: str) -> None:
    """An agent has a new name, and keeps what it spent."""
    with _lock:
        now = spending()
        if old != new and old in now.agents:
            now.agents[new] = now.agents.pop(old)
            _save(now)
