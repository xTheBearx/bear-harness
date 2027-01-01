"""Who leads whom, and who decides what an agent asks for.

Nothing here asks an agent or reads its words. A right is what the user set,
and only the tool for one waiting request can use it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

# What a lead may do for the agents under it.
RIGHTS = {
    "edits": "Approve their edits",
    "commands": "Approve their commands and simulations",
    "steer": "Stop them, to give them something else to do",
    "start": "Start new agents under itself, 4 at most",
}
STARTED = 4  # agents that one lead may start


@dataclass(frozen=True)
class Rights:
    edits: bool = True
    commands: bool | None = None  # None: as is usual for its kind of agent
    steer: bool = True
    start: bool = False

    def __post_init__(self) -> None:
        for name in RIGHTS:
            value = getattr(self, name)
            usual = name == "commands" and value is None
            if not (usual or isinstance(value, bool)):
                raise ValueError(f"The right {name} must be true or false.")


@dataclass(frozen=True)
class Place:
    """Where an agent stands."""

    lead: str = ""  # empty: it reports to the user
    standin: str = ""  # decides when this one cannot
    rights: Rights = field(default_factory=Rights)
    website: bool = False

    def may(self, right: str) -> bool:
        value = getattr(self.rights, right, False)
        # A website sees and writes all that its agent says, so its commands
        # are for the user until they say otherwise.
        return not self.website if value is None else value is True


@dataclass(frozen=True)
class Always:
    """What goes to the user even under a lead that may approve."""

    git: bool = True
    secret: bool = True
    outside: bool = True


def right_for(kind: str, always: Always) -> str:
    """The right that a request needs. Empty if only the user may decide."""
    if kind in ("edit", "command"):
        return f"{kind}s"
    if kind in ("git", "secret", "outside") and not getattr(always, kind):
        return "commands"
    return ""


class Tree:
    """Agents by name. Names that lead nowhere count as the user."""

    def __init__(self, places: dict[str, Place]) -> None:
        self.places = places

    def above(self, name: str) -> list[str]:
        """Its lead, the lead of that, and so on."""
        found: list[str] = []
        place = self.places.get(name)
        while place and place.lead in self.places:
            if place.lead == name or place.lead in found:
                return []  # a circle has nobody at its top
            found.append(place.lead)
            place = self.places[place.lead]
        return found

    def below(self, name: str) -> list[str]:
        return [n for n in self.places if name in self.above(n)]

    def led_by(self, name: str) -> list[str]:
        return [n for n in self.places if self.above(n)[:1] == [name]]

    def circle(self, name: str, lead: str) -> bool:
        """Whether an agent would end up leading itself."""
        return name == lead or lead in self.below(name)

    def decider(
        self, name: str, right: str, able: Callable[[str], bool]
    ) -> str:
        """The nearest lead with the right, or who stands in for it. Empty
        for the user. It is never the agent itself, nor one under it."""
        if not right:
            return ""
        for lead in self.above(name):
            if not self.places[lead].may(right):
                continue
            if able(lead):
                return lead
            standin = self.places[lead].standin
            return standin if self._fits(standin, name, right, able) else ""
        return ""

    def _fits(self, standin: str, name: str, right: str, able) -> bool:
        place = self.places.get(standin)
        return bool(
            place
            and standin != name
            and standin not in self.below(name)
            and (right != "commands" or place.may("commands"))
            and able(standin)
        )
