"""Agents that are programs of their own on this computer, such as Claude Code
and Codex. Bear Harness starts them and never sees how they are signed in."""

from __future__ import annotations

import os
import shlex
from dataclasses import dataclass
from pathlib import Path

from .sites import PROGRAM, Site, SiteError

LONGEST = 100_000  # characters of one message


@dataclass(frozen=True)
class Known:
    """A program that Bear Harness knows how to start."""

    title: str
    program: str  # as it is typed in a terminal
    install: str = ""  # the command that the user runs to get it
    sign_in: str = ""  # and the one that signs in
    terms: str = ""  # what its maker says of other programs that start it


KINDS = {
    "claude": Known(
        "Claude Code",
        "claude",
        "npm install -g @anthropic-ai/claude-code",
        "claude auth login",
        "Your own Claude Code is started, and it uses the sign-in you gave "
        "it. For a Claude plan, this follows Anthropic's terms as of January "
        "2027, which may change. An API key or a Console sign-in, with "
        "claude auth login --console, works the same way.",
    ),
    "codex": Known(
        "Codex",
        "codex-acp",
        "npm install -g @openai/codex @agentclientprotocol/codex-acp",
        "codex login",
        "Codex is started through codex-acp, which is a program of its own. "
        "It uses the sign-in of the Codex on this computer. OpenAI's terms "
        "for your account count.",
    ),
    "other": Known(
        "Another agent",
        "",
        terms="Any program works that speaks the Agent Client Protocol "
        "(ACP). Its maker's terms count, and Bear Harness can stop only what "
        "it asks for.",
    ),
}
# What can really be stopped, in the words of the setup window.
CONTROL = {
    "claude": "Every edit, command and web page of Claude Code comes to you "
    "or its lead first, also where its own settings allow it. Its hooks, its "
    "MCP servers and the settings in the project folder are left out.",
    "codex": "Every edit comes to you or its lead first. Commands run without "
    "asking inside Codex's sandbox, where they can read everything but change "
    "nothing. Its own rules can let more through. The chat marks what it did "
    "not ask about, but only afterwards.",
    "other": "This program decides what it asks for. What it does without "
    "asking shows in the chat only afterwards, and only if it says so.",
}


@dataclass
class OutsideSetup:
    """What is saved of such an agent. Nothing of it is secret."""

    kind: str
    command: str = ""  # the program, with a path if it has to be one
    model: str = ""  # empty: as set in the program itself
    session: str = ""  # its own conversation, to go on with
    folder: str = ""  # where that conversation is at home
    paid: float = 0.0  # what it had reported of that conversation so far
    plan: bool = False  # whether a plan pays, so its figures are no bill

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"There is no kind of agent named {self.kind!r}.")
        self.command = self.command.strip() or KINDS[self.kind].program
        self.parts()

    def parts(self) -> list[str]:
        """The command, split as a terminal does it. Raises SiteError."""
        try:
            parts = shlex.split(self.command, posix=os.name != "nt")
        except ValueError as e:
            raise SiteError(
                f"The command that starts the agent cannot be read: {e}."
            ) from e
        if not parts:
            raise SiteError("Enter the command that starts the agent.")
        return [part.strip('"') for part in parts]

    @property
    def title(self) -> str:
        if self.kind != "other":
            return KINDS[self.kind].title
        return Path(self.parts()[0]).stem

    @property
    def label(self) -> str:
        # A website's name has no spaces, so this is never one of those.
        return f"{self.title} on this computer"

    def begin_again(self) -> None:
        """Forget its conversation. The next request starts another one."""
        self.session, self.folder, self.paid = "", "", 0.0

    def go_on_from(self, old: OutsideSetup) -> None:
        """Keep the conversation if it is the same agent, set differently."""
        same = self.kind == old.kind != "other" or self.command == old.command
        if same:
            self.session, self.folder = old.session, old.folder
            self.paid, self.plan = old.paid, old.plan

    def fresh(self) -> OutsideSetup:
        """The same program for another agent."""
        return OutsideSetup(self.kind, self.command, self.model)


class OutsideSite(Site):
    """Stands where a website does, so the agent works like the others."""

    def __post_init__(self) -> None:
        self.hosts = ["this computer"]

    def save(self) -> None:
        """Nothing. What the agent needs is saved with the agent."""


def outside_site(setup: OutsideSetup) -> OutsideSite:
    return OutsideSite(
        setup.label,
        "",
        submit="auto",
        max_chars=LONGEST,
        open_in=PROGRAM,
    )
