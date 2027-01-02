"""The saved schedules: what to ask an agent, and when."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

from .schedule_times import Timing
from .sites import home


@dataclass
class Schedule:
    """A request of the user that goes out by itself. It gives no right."""

    id: int  # also in the messages, which tell what came of it
    project: str  # it only runs while this folder is open
    agent: str
    text: str
    timing: Timing
    on: bool = True
    catch_up: bool = False  # send it late if the program was closed
    next: float | None = None  # when it is due
    sent: float = 0.0  # when it went out last
    note: str = ""  # what happened instead, if it did not go out
    why: str = ""  # the same in a sentence


def schedules_file() -> Path:
    return home() / "schedules.json"


def load_schedules() -> tuple[list[Schedule], str]:
    """The schedules, and what to tell the user if they are unreadable."""
    path = schedules_file()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [_read(one) for one in data["schedules"]], ""
    except FileNotFoundError:
        return [], ""  # nothing was saved yet
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        aside = path.with_name("schedules-unreadable.json")
        try:
            path.replace(aside)  # or the next save would write over it
        except OSError:
            aside = path
        return [], (
            f"Your schedules could not be read from {aside}, so none of them "
            f"runs: {e}"
        )


def _read(one: dict) -> Schedule:
    timing = one["timing"]
    due = one.get("next")
    return Schedule(
        int(one["id"]),
        str(one["project"]),
        str(one["agent"]),
        str(one["text"]),
        Timing(
            str(timing["kind"]),
            str(timing.get("at", "")),
            tuple(map(int, timing.get("days", ()))),
            int(timing.get("minutes", 0)),
        ),
        # Only a plain true lets something start by itself.
        one.get("on") is True,
        one.get("catch_up") is True,
        None if due is None else float(due),
        float(one.get("sent", 0)),
        str(one.get("note", "")),
        str(one.get("why", "")),
    )


def save_schedules(schedules: list[Schedule]) -> None:
    """Raises OSError."""
    path = schedules_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_suffix(".new")
    text = json.dumps(
        {"schedules": [asdict(one) for one in schedules]},
        indent=2,
        ensure_ascii=False,
    )
    draft.write_text(text + "\n", encoding="utf-8")
    os.replace(draft, path)
