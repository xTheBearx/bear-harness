"""The agents the user set up: their names, websites and tasks."""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from .protocol import ROLE
from .sites import home

NAME_LENGTH = 24


@dataclass
class AgentProfile:
    """Who works in a chat. One with a name of its own is kept for the next
    start, without its conversation."""

    name: str
    site: str = ""
    task: str = ""
    kept: bool = False

    @property
    def role(self) -> str:
        """What the AI is told of itself."""
        if not (self.kept and self.task):
            return ""
        return ROLE.format(name=self.name, task=self.task)


def team_file() -> Path:
    return home() / "agents.json"


def load_team() -> tuple[list[AgentProfile], str]:
    """The saved agents, and what to tell the user if they cannot be read."""
    path = team_file()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        team = [
            AgentProfile(
                str(one["name"]), str(one["site"]), str(one["task"]), True
            )
            for one in data["agents"]
        ]
        return team, ""
    except FileNotFoundError:
        return [], ""
    except (OSError, ValueError, KeyError, TypeError) as e:
        aside = path.with_name("agents-unreadable.json")
        try:
            path.replace(aside)  # or the next save would write over it
        except OSError:
            aside = path
        return [], f"Your saved agents could not be read from {aside}: {e}"


def save_team(team: list[AgentProfile]) -> None:
    path = team_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    agents = [asdict(one) for one in team]
    for one in agents:
        del one["kept"]
    draft = path.with_suffix(".new")
    draft.write_text(
        json.dumps({"agents": agents}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    os.replace(draft, path)


def name_problem(name: str, taken: set[str]) -> str:
    """Why an agent cannot have this name. Empty if it can."""
    if not name:
        return "Enter a name."
    if len(name) > NAME_LENGTH:
        return f"Use at most {NAME_LENGTH} characters for the name."
    if not re.fullmatch(r"\w[\w-]*", name):
        return "Use letters, digits, - and _ for the name, without spaces."
    if name.casefold() in {other.casefold() for other in taken}:
        return f"There is already an agent named {name}."
    return ""


def free_name(base: str, taken: set[str]) -> str:
    """A name that no other agent has."""
    used = {name.casefold() for name in taken}
    name, number = base, 1
    while name.casefold() in used:
        number += 1
        name = f"{base}-{number}"
    return name
