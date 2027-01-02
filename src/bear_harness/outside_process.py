"""Start a program, talk to it line by line, and leave nothing of it behind."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import subprocess
from collections.abc import AsyncIterator
from pathlib import Path

from .driver import BrowserError
from .tools import kill_tree, tidy

LINE = 64 * 1024 * 1024  # the longest line, as one can hold whole files
KEPT = 4000  # characters of what it wrote about its problems
# Set by a Claude Code that Bear Harness itself was started from.
INNER = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SSE_PORT")


class OutsideError(BrowserError):
    """The program did not do its part, and what the user can do."""


class NotInstalled(OutsideError):
    pass


class NotSignedIn(OutsideError):
    pass


def find(parts: list[str]) -> list[str]:
    """The command with the full path of its program."""
    path = shutil.which(parts[0])
    if not path:
        raise NotInstalled(f"{parts[0]} was not found on this computer.")
    return [path, *parts[1:]]


def surroundings(**more: str) -> dict[str, str]:
    """The environment for it: the one of the user, without what would tell
    it that it runs inside another agent."""
    mine = {k: v for k, v in os.environ.items() if k not in INNER}
    return mine | more


class Program:
    """One run of a program."""

    def __init__(self, title: str) -> None:
        self.title = title
        self.proc: asyncio.subprocess.Process | None = None
        self._errors = ""
        self._listening: asyncio.Task | None = None

    async def start(
        self, command: list[str], folder: Path, env: dict[str, str]
    ) -> None:
        """Raises OutsideError if it cannot be started."""
        hidden = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        try:
            self.proc = await asyncio.create_subprocess_exec(
                *find(command),
                cwd=folder,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                limit=LINE,
                start_new_session=os.name != "nt",
                creationflags=hidden,
            )
        except (OSError, ValueError) as e:
            raise OutsideError(f"{self.title} did not start: {e}") from e
        self._listening = asyncio.create_task(self._listen())

    async def _listen(self) -> None:
        while part := await self.proc.stderr.read(4096):
            text = part.decode("utf-8", "replace")
            self._errors = (self._errors + text)[-KEPT:]

    @property
    def running(self) -> bool:
        return bool(self.proc) and self.proc.returncode is None

    async def write(self, text: str, last: bool = False) -> None:
        """Raises OutsideError if it no longer listens."""
        try:
            self.proc.stdin.write(text.encode("utf-8"))
            await self.proc.stdin.drain()
            if last:
                self.proc.stdin.close()
        except (OSError, RuntimeError) as e:
            raise OutsideError(await self.ended()) from e

    async def messages(self) -> AsyncIterator[dict]:
        """What it says, one JSON object for each line, until it is over."""
        while True:
            try:
                line = await self.proc.stdout.readline()
            except ValueError as e:
                text = f"{self.title} sent a line that is too long to read."
                raise OutsideError(text) from e
            if not line:
                return
            try:
                message = json.loads(line)
            except ValueError:
                continue  # programs also print other things
            if isinstance(message, dict):
                yield message

    async def problems(self) -> str:
        """The last lines that it wrote about what went wrong."""
        if self._listening:
            await asyncio.wait({self._listening}, timeout=1)
        lines = tidy(self._errors).strip().splitlines()
        return "\n".join(lines[-6:])

    async def ended(self) -> str:
        """Why it is no longer there, for the user."""
        if self.proc:
            try:
                await asyncio.wait_for(self.proc.wait(), 2)
            except TimeoutError:
                return f"{self.title} no longer answers."
        code = self.proc.returncode if self.proc else "unknown"
        why = await self.problems()
        text = f"{self.title} ended by itself, with exit code {code}."
        again = "Send again to start it again."
        return f"{text} {again}" + (f" It said:\n{why}" if why else "")

    async def interrupt(self, seconds: float) -> bool:
        """Ask it to stop what it does. Returns whether it ended in time.
        Windows has no such request for a program without a console."""
        if not self.running:
            return True
        if os.name == "nt":
            return False
        for sign in (signal.SIGINT, signal.SIGTERM):
            try:
                self.proc.send_signal(sign)
                await asyncio.wait_for(self.proc.wait(), seconds)
            except TimeoutError:
                continue  # the next one is stronger
            except ProcessLookupError:
                pass  # it has just ended
            return True
        return False

    async def close(self, seconds: float = 2) -> None:
        """End it, with all that it started."""
        if not self.proc:
            return
        if self.running:
            try:
                self.proc.stdin.close()
                await asyncio.wait_for(self.proc.wait(), seconds)
            except (OSError, RuntimeError, TimeoutError):
                pass  # it is killed below
        if os.name != "nt" or self.running:
            await kill_tree(self.proc)
        if self._listening:
            self._listening.cancel()
