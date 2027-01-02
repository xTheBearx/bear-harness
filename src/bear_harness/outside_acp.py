"""Agents that speak the Agent Client Protocol (ACP), such as Codex.

This is version 1 of it, the stable one: JSON-RPC over the input and output of
the program, a line for each message. Bear Harness offers it no files and no
terminal of its own, so it can only use what it has, and ask.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import shlex
from importlib.metadata import version
from pathlib import Path

from .outside_process import (
    NotSignedIn,
    OutsideError,
    Program,
    surroundings,
)
from .outside_service import KINDS
from .outside_talk import (
    COMMAND,
    EDIT,
    OTHER,
    READ,
    WEB,
    Act,
    Diff,
    Talk,
)

VERSION = 1
SIGN_IN, UNKNOWN = -32000, -32601  # codes of errors
# An agent says that it summarized its conversation only if this is asked for.
WANTED = {"session": {"compaction": {}}}
# Codex starts in the mode that asks for every edit, and opens no browser.
SURROUNDINGS = {"codex": {"INITIAL_AGENT_MODE": "read-only", "NO_BROWSER": "1"}}
# The modes that ask most, where a program has them.
CAREFUL = {"codex": ("read-only",), "other": ("default", "ask", "manual")}
_KINDS = {
    "edit": EDIT,
    "execute": COMMAND,
    "read": READ,
    "search": READ,
    "fetch": WEB,
}
_SHELLS = ("sh", "bash", "zsh", "dash", "fish")
DECLINED = (
    "These were declined, so you were stopped:\n{what}\nDo not try them "
    "another way. Go on with what is left without them, or say that you "
    "cannot."
)


class Refused(Exception):
    """The program answered a request with an error."""

    def __init__(self, error: dict) -> None:
        super().__init__(str(error.get("message") or "It did not say why."))
        self.code = error.get("code")


def _inner(command) -> str:
    """A command without the shell that it was wrapped in."""
    if isinstance(command, list):
        parts = [str(part) for part in command]
        command = shlex.join(parts)
    else:
        command = str(command or "")
        try:
            parts = shlex.split(command)
        except ValueError:
            return command
    wrapped = len(parts) == 3 and parts[1] in ("-c", "-lc")
    return parts[2] if wrapped and Path(parts[0]).name in _SHELLS else command


def act_of(call: dict) -> Act:
    """What a tool call is about, from all that was said of it."""
    given = call.get("rawInput")
    given = given if isinstance(given, dict) else {}
    act = Act(
        str(call.get("toolCallId")),
        _KINDS.get(call.get("kind"), OTHER),
        str(call.get("title") or "Something without a name"),
    )
    act.paths = [str(p["path"]) for p in call.get("locations", [])]
    act.folder = str(given.get("cwd") or "")
    if act.kind == COMMAND:
        act.command = _inner(given.get("command", given.get("cmd")))
    act.diffs = [
        Diff(str(part["path"]), part.get("oldText"), str(part["newText"]))
        for part in call.get("content", [])
        if part.get("type") == "diff"
    ]
    if act.kind in (OTHER, WEB) and given:
        act.detail = json.dumps(given, indent=2, ensure_ascii=False)[:4000]
    return act


def _printed(update: dict) -> str:
    """What came out of a tool call, as far as the program says it."""
    meta = (update.get("_meta") or {}).get("terminal_output_delta") or {}
    parts = [str(meta.get("data", ""))]
    for part in update.get("content") or []:
        if part.get("type") == "content":
            parts.append(str(part.get("content", {}).get("text", "")))
    return "".join(parts)


class AcpTalk(Talk):
    def __init__(self, listener) -> None:
        super().__init__(listener)
        self.run: Program | None = None
        self._ids = itertools.count(1)
        self._open: dict[int, asyncio.Future] = {}
        self._reading: asyncio.Task | None = None
        self._asking: set[asyncio.Task] = set()
        self._calls: dict[str, dict] = {}  # all that is known of each
        self._outputs: dict[str, str] = {}
        self._said: list[str] = []  # the parts of what it says now
        self._declined: list[str] = []
        self._stopping = False
        self._deaf = False  # while it repeats an earlier conversation

    # --- getting ready --------------------------------------------------------

    async def open(self, folder: Path) -> bool:
        setup = self.setup
        same = setup.session and setup.folder == str(folder)
        if self.run and self.run.running and same:
            return True
        await self.close()
        await self._start(folder)
        about = await self._first()
        where = {"cwd": str(folder), "mcpServers": []}
        knows = bool(same) and await self._go_on(about, where)
        if not knows:
            setup.begin_again()
            found = await self._call("session/new", where)
            setup.session, setup.folder = found["sessionId"], str(folder)
            await self._be_careful(found)
        return knows

    async def _start(self, folder: Path) -> None:
        setup = self.setup
        self.run = Program(setup.title)
        more = SURROUNDINGS.get(setup.kind, {})
        await self.run.start(setup.parts(), folder, surroundings(**more))
        self._reading = asyncio.create_task(self._read(self.run))

    async def _first(self) -> dict:
        """Agree on the version. Returns what the program can do."""
        me = {"name": "bear-harness", "version": version("bear-harness")}
        try:
            async with asyncio.timeout(60):
                found = await self._call(
                    "initialize",
                    {
                        "protocolVersion": VERSION,
                        "clientCapabilities": WANTED,
                        "clientInfo": me | {"title": "Bear Harness"},
                    },
                )
        except TimeoutError:
            await self.close()
            raise OutsideError(
                f"{self.setup.title} does not answer in the Agent Client "
                "Protocol. Check the command that starts it."
            ) from None
        if found.get("protocolVersion") != VERSION:
            raise OutsideError(
                f"{self.setup.title} speaks another version of the Agent "
                "Client Protocol. Bear Harness needs version 1."
            )
        return found.get("agentCapabilities") or {}

    async def _go_on(self, about: dict, where: dict) -> bool:
        """Open its earlier conversation again, if it can."""
        can = "resume" in (about.get("sessionCapabilities") or {})
        if not (can or about.get("loadSession")):
            return False
        method = "session/resume" if can else "session/load"
        self._deaf = True
        try:
            which = {"sessionId": self.setup.session}
            found = await self._call(method, where | which)
        except OutsideError as e:
            if isinstance(e, NotSignedIn) or not self.run.running:
                raise
            return False
        finally:
            self._deaf = False
        await self._be_careful(found or {})
        return True

    async def _be_careful(self, found: dict) -> None:
        """Let it ask as much as it can."""
        modes = found.get("modes") or {}
        known = {m.get("id") for m in modes.get("availableModes") or []}
        wanted = CAREFUL.get(self.setup.kind, ())
        mode = next((m for m in wanted if m in known), "")
        if not mode or modes.get("currentModeId") == mode:
            return
        which = {"sessionId": self.setup.session, "modeId": mode}
        await self._call("session/set_mode", which)

    # --- requests -------------------------------------------------------------

    async def _call(self, method: str, params: dict) -> dict:
        """Raises OutsideError with what the program says is wrong."""
        number = next(self._ids)
        future = asyncio.get_running_loop().create_future()
        self._open[number] = future
        try:
            await self._write(id=number, method=method, params=params)
            return await future
        except Refused as e:
            title = self.setup.title
            if e.code == SIGN_IN:
                raise NotSignedIn(self._sign_in()) from e
            raise OutsideError(f"{title} could not go on: {e}") from e
        finally:
            self._open.pop(number, None)

    def _sign_in(self) -> str:
        how = KINDS[self.setup.kind].sign_in
        do = f"Run {how} in a terminal" if how else "Sign in to it yourself"
        return (
            f"{self.setup.title} is not signed in. {do}, and then try "
            "again. Bear Harness never asks for the sign-in."
        )

    async def _write(self, **message) -> None:
        line = json.dumps({"jsonrpc": "2.0"} | message, ensure_ascii=False)
        await self.run.write(line + "\n")

    async def _read(self, run: Program) -> None:
        problem = ""
        try:
            async for message in run.messages():
                self._take(message)
        except OutsideError as e:
            problem = str(e)
        problem = problem or await run.ended()
        for future in self._open.values():
            if not future.done():
                future.set_exception(OutsideError(problem))

    def _take(self, message: dict) -> None:
        method, params = message.get("method"), message.get("params") or {}
        if not method:
            self._answered(message)
        elif "id" in message:
            work = self._serve(message["id"], method, params)
            task = asyncio.create_task(work)
            self._asking.add(task)
            task.add_done_callback(self._asking.discard)
        elif method == "session/update" and not self._deaf:
            self._hear(params.get("update") or {})

    def _answered(self, message: dict) -> None:
        future = self._open.get(message.get("id"))
        if not future or future.done():
            return
        if error := message.get("error"):
            future.set_exception(Refused(error))
        else:
            future.set_result(message.get("result") or {})

    # --- one message ----------------------------------------------------------

    async def say(self, text: str, sent) -> None:
        self._stopping = False
        while True:
            self._declined.clear()
            prompt = [{"type": "text", "text": text}]
            which = {"sessionId": self.setup.session, "prompt": prompt}
            work = asyncio.create_task(self._call("session/prompt", which))
            await asyncio.sleep(0)
            sent()
            try:
                why = (await work).get("stopReason")
            finally:
                self._flush()
                work.cancel()
            if why != "cancelled" or self._stopping or not self._declined:
                break
            text = DECLINED.format(what="\n".join(self._declined))
        self._explain(why)

    def _explain(self, why: str) -> None:
        title = self.setup.title
        if why == "refusal":
            raise OutsideError(f"{title} refused to go on with this.")
        if why in ("max_tokens", "max_turn_requests"):
            self.to.waits(f"{title} stopped at a limit of its own")

    def _hear(self, update: dict) -> None:
        kind = update.get("sessionUpdate")
        if kind == "agent_message_chunk":
            self._said.append(str(update.get("content", {}).get("text", "")))
        elif kind in ("tool_call", "tool_call_update"):
            self._flush()
            self._follow(update)
        elif kind == "compaction_update":
            if update.get("status") == "completed":
                self.to.summarized()
        elif kind == "usage_update":
            cost = update.get("cost") or {}
            if cost.get("currency") == "USD":
                self.to.costs(float(cost.get("amount", 0)))

    def _flush(self) -> None:
        """What it said up to here is one message."""
        text, self._said = "".join(self._said), []
        if text.strip():
            self.to.words(text)

    def _merge(self, update: dict) -> dict:
        number = str(update.get("toolCallId"))
        known = self._calls.setdefault(number, {})
        known |= {k: v for k, v in update.items() if v is not None}
        return known

    def _follow(self, update: dict) -> None:
        number = str(update.get("toolCallId"))
        new = number not in self._calls
        call = self._merge(update)
        printed = self._outputs.get(number, "") + _printed(update)
        self._outputs[number] = printed
        if call.get("kind") == "think":
            return
        if new:
            self.to.began(act_of(call))
        if (state := update.get("status")) in ("completed", "failed"):
            self.to.ended(number, state == "completed", printed)
            self._outputs.pop(number, None)

    # --- what it asks for -----------------------------------------------------

    async def _serve(self, number, method: str, params: dict) -> None:
        if method != "session/request_permission":
            text = "Bear Harness does not offer this."
            error = {"code": UNKNOWN, "message": text}
            await self._write(id=number, error=error)
            return
        outcome = {"outcome": "cancelled"}
        try:
            outcome = await self._permit(params)
        finally:
            if self.run.running:
                await self._write(id=number, result={"outcome": outcome})

    async def _permit(self, params: dict) -> dict:
        """Only ever allows once. What may be done again is decided here, and
        not in the settings of the program."""
        act = act_of(self._merge(params.get("toolCall") or {}))
        options = {o["kind"]: o for o in reversed(params.get("options") or [])}
        refusal = "It can only be allowed for good, and that is not possible."
        if "allow_once" in options:
            refusal = await self.to.wants(act)
        if refusal is not None:
            what = act.command or ", ".join(act.paths) or act.title
            self._declined.append(f"- {what}: {refusal}")
        kind = "allow_once" if refusal is None else "reject_once"
        if kind not in options:
            return {"outcome": "cancelled"}
        return {"outcome": "selected", "optionId": options[kind]["optionId"]}

    # --- the end --------------------------------------------------------------

    async def stop(self) -> None:
        """It has to say when it has stopped. One that does not is ended, and
        started again for the next message."""
        self._stopping = True
        for task in list(self._asking):
            task.cancel()
        waiting = [f for f in self._open.values() if not f.done()]
        if not (self.run and self.run.running):
            return
        try:
            which = {"sessionId": self.setup.session}
            await self._write(method="session/cancel", params=which)
        except OutsideError:
            await self.close()  # it cannot be asked any more
            return
        if waiting:
            _, late = await asyncio.wait(waiting, timeout=5)
            if late:
                await self.close()

    async def close(self) -> None:
        for task in list(self._asking):
            task.cancel()
        if self.run:
            await self.run.close()
        if self._reading:
            self._reading.cancel()
        self.run = self._reading = None
        self._calls.clear()
        self._outputs.clear()
