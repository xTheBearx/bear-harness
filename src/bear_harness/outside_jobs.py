"""Try whether an outside agent is installed and signed in. Nothing is sent
to its provider, so it costs nothing."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from .outside_acp import AcpTalk
from .outside_claude import NOT_SIGNED_IN
from .outside_process import (
    NotInstalled,
    NotSignedIn,
    OutsideError,
    find,
    surroundings,
)
from .outside_service import KINDS, OutsideSetup

PAID_BY = {
    "claude.ai": "with a Claude plan",
    "oauth_token": "with a token of a Claude plan",
    "api_key": "with an API key",
    "api_key_helper": "with an API key",
    "third_party": "through a cloud provider",
}


@dataclass(frozen=True)
class Found:
    """What came of it."""

    ok: bool
    text: str
    do: str = ""  # a command that the user can run to put it right


class _Nobody:
    """Hears a program that is only tried."""

    def __init__(self, setup: OutsideSetup) -> None:
        self.setup = setup

    def words(self, *_args) -> None:
        """Nothing is asked, so it has nothing to say."""

    began = ended = costs = waits = words


async def _output(command: list[str]) -> str:
    """What a short command prints. Raises OutsideError."""
    hidden = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        proc = await asyncio.create_subprocess_exec(
            *find(command),
            env=surroundings(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=hidden,
        )
    except OSError as e:
        raise OutsideError(f"It did not start: {e}") from e
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), 30)
    except TimeoutError:
        raise OutsideError("It started, but does not answer.") from None
    finally:
        if proc.returncode is None:
            proc.kill()
    return out.decode("utf-8", "replace").strip()


async def _try_claude(setup: OutsideSetup) -> str:
    version = (await _output([*setup.parts(), "--version"])).split(" ")[0]
    try:
        text = await _output([*setup.parts(), "auth", "status"])
        state = json.loads(text)
    except ValueError:
        state = None
    if not isinstance(state, dict) or not version[:1].isdigit():
        raise OutsideError(
            "This is not a Claude Code that Bear Harness can use. Update it "
            "with claude update, or check the command."
        )
    if not state.get("loggedIn"):
        raise NotSignedIn(NOT_SIGNED_IN)
    how = PAID_BY.get(state.get("authMethod"), "")
    return f"Claude Code {version} is here and signed in {how}".strip()


async def _try_acp(setup: OutsideSetup) -> str:
    """Start it in an empty folder, open a conversation and end it again."""
    talk = AcpTalk(_Nobody(replace(setup.fresh())))
    with tempfile.TemporaryDirectory() as folder:
        try:
            await talk.open(Path(folder).resolve())
        finally:
            await talk.close()
    return f"{setup.title} is here and signed in"


async def look(setup: OutsideSetup) -> Found:
    known = KINDS[setup.kind]
    try:
        work = _try_claude if setup.kind == "claude" else _try_acp
        return Found(True, f"{await work(setup)}. Nothing was sent.")
    except NotInstalled as e:
        how = " Install it with this command." if known.install else ""
        return Found(False, f"{e}{how}", known.install)
    except NotSignedIn as e:
        return Found(False, str(e), known.sign_in)
    except OutsideError as e:
        return Found(False, str(e))


class OutsideJobs(QObject):
    """Answers come back as a signal. One is looked at at a time."""

    checked = Signal(object, object)  # the OutsideSetup and a Found

    def __init__(self, backend) -> None:
        super().__init__()
        self.backend = backend
        self._work: asyncio.Task | None = None  # only for the backend thread

    def check(self, setup: OutsideSetup) -> None:
        self.backend.submit(self._look(setup))

    def stop(self) -> None:
        """Nobody waits for the answer any more."""
        self.backend.submit(self._cancel())

    async def _look(self, setup: OutsideSetup) -> None:
        await self._cancel()
        self._work = asyncio.create_task(look(setup))
        await asyncio.wait({self._work})
        if not self._work.cancelled():
            self.checked.emit(setup, self._work.result())

    async def _cancel(self) -> None:
        if self._work:
            self._work.cancel()
            await asyncio.wait({self._work})
