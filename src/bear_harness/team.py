"""The agents the user set up: their names, websites and tasks."""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .api_service import ApiSetup, api_site
from .hierarchy import Place, Rights, Tree
from .outside_service import OutsideSetup, outside_site
from .protocol import NAMED, REMINDER, TASK, TASK_BY_LEAD
from .roles import told_role
from .sites import Site, SiteError, home, load_site

NAME_LENGTH = 24
# Settings that are only saved if there is something in them.
LEFT_OUT = (
    "outside",
    "api",
    "duty",
    "lead",
    "standin",
    "started",
    "own_copy",
    "copy_id",
)


@dataclass
class AgentProfile:
    """Who works in a chat. One with a name of its own is kept for the next
    start, without its conversation."""

    name: str
    site: str = ""
    task: str = ""
    kept: bool = False
    api: ApiSetup | None = None  # for one that works without a website
    lead: str = ""  # the agent it reports to; empty for the user
    standin: str = ""  # decides for the agents under it when it cannot
    rights: Rights = field(default_factory=Rights)  # over those agents
    started: bool = False  # by its lead, not by the user
    duty: str = ""  # its role: one of ROLES, or words of the user
    used: bool = False  # it has had a request, now or before
    own_copy: bool = False  # works in a copy of the project of its own
    copy_id: str = ""  # the name of that copy, once it had one
    outside: OutsideSetup | None = None  # for a program on this computer
    # Its chat is new, so the AI knows nothing of what was said before. Never
    # saved, as no chat outlives the program.
    forgot: bool = field(default=False, compare=False)

    def open_site(self) -> Site:
        """Where it works. Raises SiteError."""
        if self.outside:
            return outside_site(self.outside)
        return api_site(self.api) if self.api else load_site(self.site)

    @property
    def pageless(self) -> bool:
        """Whether it works without a website."""
        return bool(self.api or self.outside)

    @property
    def remembers(self) -> bool:
        """Whether it can go on with its own conversation after a restart."""
        return bool(self.outside and self.outside.session)

    @property
    def role(self) -> str:
        """What the AI is told of itself."""
        if not (self.kept and (self.task or self.duty)):
            return ""
        name = NAMED.format(name=self.name)
        task = TASK_BY_LEAD if self.started else TASK
        task = task.format(task=self.task) if self.task else ""
        if not self.duty:
            return f"{name} {task}"
        return "\n".join(filter(None, (name, told_role(self.duty), task)))

    @property
    def reminder(self) -> str:
        """What the AI is told first in a new chat, if it worked before. It
        says who it is and gives no right."""
        before = self.used and (self.forgot or self.remembers)
        if not (self.kept and before):
            return ""
        who = self.role or NAMED.format(name=self.name)
        return REMINDER.format(who=who)

    def another(self, name: str, task: str) -> AgentProfile:
        """A new agent that works in the same way."""
        mine = self.outside.fresh() if self.outside else None
        return AgentProfile(name, self.site, task, api=self.api, outside=mine)

    def begin_again(self) -> None:
        """It gets a new chat."""
        self.forgot = self.kept and self.used and not self.remembers

    @property
    def seat(self) -> str:
        """The copy that it works in. Empty for the project folder."""
        return self.copy_id if self.own_copy else ""

    @property
    def place(self) -> Place:
        return Place(self.lead, self.standin, self.rights, not self.pageless)


def team_file() -> Path:
    return home() / "agents.json"


def load_team() -> tuple[list[AgentProfile], str]:
    """The saved agents, and what to tell the user if they cannot be read."""
    path = team_file()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return _sound([_read(one) for one in data["agents"]]), ""
    except FileNotFoundError:
        return [], ""  # nothing was saved yet
    except (OSError, ValueError, KeyError, TypeError, SiteError) as e:
        aside = path.with_name("agents-unreadable.json")
        try:
            path.replace(aside)  # or the next save would write over it
        except OSError:
            aside = path
        return [], f"Your saved agents could not be read from {aside}: {e}"


def _read(one: dict) -> AgentProfile:
    api = ApiSetup(**one["api"]) if one.get("api") else None
    outside = one.get("outside")
    return AgentProfile(
        str(one["name"]),
        str(one["site"]),
        str(one["task"]),
        True,
        api,
        str(one.get("lead", "")),
        str(one.get("standin", "")),
        Rights(**one.get("rights", {})),
        one.get("started") is True,
        str(one.get("duty", "")),
        one.get("used") is not False,  # older files do not say
        one.get("own_copy") is True,
        str(one.get("copy_id", "")),
        OutsideSetup(**outside) if outside else None,
    )


def _sound(team: list[AgentProfile]) -> list[AgentProfile]:
    """Agents whose lead is gone, or that lead themselves in a circle, report
    to the user."""
    tree = Tree({a.name: a.place for a in team})
    for agent in team:
        if not tree.above(agent.name):
            agent.lead = ""
    return team


def forget_name(team: list[AgentProfile], old: str, new: str = "") -> None:
    """A lead or a stand-in has another name, or is gone."""
    for agent in team:
        agent.lead = new if agent.lead == old else agent.lead
        agent.standin = new if agent.standin == old else agent.standin


def save_team(team: list[AgentProfile]) -> None:
    path = team_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    agents = [asdict(one) for one in team]
    for one in agents:
        del one["kept"], one["forgot"]
        for name in LEFT_OUT:
            if not one[name]:
                del one[name]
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
    if name.casefold() in ("you", "user"):
        return "Choose another name, as this one stands for you."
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
