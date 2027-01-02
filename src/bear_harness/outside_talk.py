"""What all outside agents have in common, whatever language they speak."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from .outside_service import OutsideSetup

# The kinds of things an agent does. Anything else is "other".
EDIT, COMMAND, READ, WEB, OTHER = "edit", "command", "read", "web", "other"


class LostChat(Exception):
    """The program does not know its earlier conversation any more."""


@dataclass
class Diff:
    """A change to one file, whole or only the part that changes."""

    path: str
    old: str | None  # None: there was no such file, as far as it says
    new: str
    every: bool = False  # whether each place with the old text changes


@dataclass
class Act:
    """One thing that an agent does with its own tools."""

    id: str
    kind: str = OTHER
    title: str = ""
    command: str = ""
    folder: str = ""  # where the command starts, if it says so
    paths: list[str] = field(default_factory=list)
    diffs: list[Diff] = field(default_factory=list)
    detail: str = ""
    asked: bool = False  # whether it asked before it did it


class Listener(Protocol):
    """Who hears what an agent says and does: the chat."""

    setup: OutsideSetup

    def words(self, text: str) -> None: ...

    def began(self, act: Act) -> None: ...

    def ended(self, number: str, ok: bool, result: str) -> None: ...

    async def wants(self, act: Act) -> str | None:
        """Returns None if it may, else what to tell it."""

    def costs(self, total: float) -> None:
        """Dollars of the whole conversation, as it reports them."""

    def waits(self, text: str) -> None: ...

    def summarized(self) -> None:
        """It goes on with a summary, so it may have lost what it was told."""


class Talk:
    """One conversation with a program."""

    def __init__(self, listener: Listener) -> None:
        self.to = listener

    @property
    def setup(self) -> OutsideSetup:
        return self.to.setup

    async def open(self, folder: Path) -> bool:
        """Get ready. Returns whether it knows its earlier conversation."""
        raise NotImplementedError

    async def say(self, text: str, sent) -> None:
        """Hand over a message and wait until the agent is done with it.
        ``sent`` is called once it has arrived. Raises LostChat if the earlier
        conversation is gone, before anything was sent."""
        raise NotImplementedError

    async def stop(self) -> None:
        """Stop what it does now."""

    async def close(self) -> None:
        """Nothing of it may be left."""
