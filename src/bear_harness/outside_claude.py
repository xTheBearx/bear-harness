"""Claude Code in the mode that it has for scripts.

Each message is a run of its own of the program that the user installed and
signed in to. It goes on with the same conversation, and nothing runs between
two messages. What it asks for comes back through the ask server.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory

from .ask_server import NAME, SECRET, TOOL, AskServer
from .outside_process import (
    NotSignedIn,
    OutsideError,
    Program,
    surroundings,
)
from .outside_talk import (
    COMMAND,
    EDIT,
    OTHER,
    READ,
    WEB,
    Act,
    Diff,
    LostChat,
    Talk,
)

# A rule that asks wins over every rule that allows, also those of the user.
ASKS = (
    *("Bash", "PowerShell", "Edit", "Write", "NotebookEdit", "Read"),
    *("Glob", "Grep", "WebFetch", "WebSearch", "Skill"),
)
# These need a person at a terminal, or work on after the turn is over.
LEFT_OUT = (
    *("AskUserQuestion", "CronCreate", "CronDelete", "CronList", "Monitor"),
    *("EnterPlanMode", "ExitPlanMode", "EnterWorktree", "ExitWorktree"),
    *("ListAgents", "ScheduleWakeup", "SendMessage", "Workflow"),
)
SETTINGS = {
    "disableAllHooks": True,
    "permissions": {
        "ask": list(ASKS),
        "disableBypassPermissionsMode": "disable",
    },
    "sandbox": {"autoAllowBashIfSandboxed": False},
}
WEEK = str(7 * 24 * 3600 * 1000)  # milliseconds that an approval can take
LOST = "No conversation found"
NOT_SIGNED_IN = (
    "Claude Code is not signed in. Run claude auth login in a terminal, and "
    "then try again. Bear Harness never asks for the sign-in."
)
_KINDS = {
    **dict.fromkeys(("Bash", "PowerShell"), COMMAND),
    **dict.fromkeys(("Edit", "Write", "NotebookEdit"), EDIT),
    **dict.fromkeys(("Read", "Glob", "Grep"), READ),
    **dict.fromkeys(("WebFetch", "WebSearch"), WEB),
}
# What changes nothing by itself. A helper of its own asks like it does.
_INNER = {
    "Agent": "Start a helper of its own",
    "ReportFindings": "Note what it found",
    "TodoWrite": "Plan its steps",
    "ToolSearch": "Look for a tool",
}
_KINDS |= dict.fromkeys(_INNER, READ)


def act_of(number: str, tool: str, given: dict) -> Act:
    """What a tool call of Claude Code is about."""
    names = ("file_path", "notebook_path", "path")
    path = next((str(given[n]) for n in names if given.get(n)), "")
    act = Act(number, _KINDS.get(tool, OTHER), _INNER.get(tool, tool))
    act.paths = [path] if path else []
    act.command = str(given.get("command", ""))
    act.detail = str(given.get("url") or given.get("query") or "")
    if given.get("run_in_background"):
        act.detail = "It keeps running in the background."
    if tool == "Edit":
        old, new = given.get("old_string"), given.get("new_string")
        every = given.get("replace_all") is True
        act.diffs = [Diff(path, str(old), str(new), every)]
    elif tool == "Write":
        act.diffs = [Diff(path, None, str(given.get("content", "")))]
    elif act.kind in (OTHER, EDIT):
        act.detail = json.dumps(given, indent=2, ensure_ascii=False)[:4000]
    return act


def _plain(content) -> str:
    """The text of a tool result."""
    if isinstance(content, str):
        return content
    parts = content if isinstance(content, list) else []
    return "\n".join(str(p.get("text", "")) for p in parts if "text" in p)


class ClaudeTalk(Talk):
    def __init__(self, listener, server: AskServer) -> None:
        super().__init__(listener)
        self.server = server
        self.run: Program | None = None
        self.folder = Path()
        self._result: dict | None = None
        self._signed_out = False

    async def open(self, folder: Path) -> bool:
        setup, self.folder = self.setup, folder
        knows = bool(setup.session) and setup.folder == str(folder)
        if not knows:
            setup.begin_again()
        return knows

    # --- one message ----------------------------------------------------------

    def _command(self, files: tuple[Path, Path]) -> list[str]:
        setup, (settings, servers) = self.setup, files
        which = ("--resume", setup.session)
        if not setup.session:
            which = ("--session-id", str(uuid.uuid4()))
        command = [
            *setup.parts(),
            "--print",
            *("--output-format", "stream-json", "--verbose"),
            *("--setting-sources", "user"),
            *("--settings", str(settings)),
            *("--mcp-config", str(servers), "--strict-mcp-config"),
            *("--permission-prompt-tool", f"mcp__{NAME}__{TOOL}"),
            *("--permission-mode", "default"),
            *("--disallowedTools", ",".join(LEFT_OUT)),
            *which,
        ]
        return command + (["--model", setup.model] if setup.model else [])

    def _files(self, place: Path) -> tuple[Path, Path]:
        """Files and no text on the command line, which other users of this
        computer can read and Windows takes apart."""
        settings, servers = place / "claude.json", place / "servers.json"
        for path, data in (
            (settings, SETTINGS),
            (servers, {"mcpServers": {NAME: self.server.entry()}}),
        ):
            path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return settings, servers

    async def say(self, text: str, sent) -> None:
        # No secret is in these files, only the name of the variable with it.
        with TemporaryDirectory(ignore_cleanup_errors=True) as place:
            await self._work(
                self._command(self._files(Path(place))), text, sent
            )

    async def _work(self, command: list[str], text: str, sent) -> None:
        secret = self.server.open(self._wants)
        env = {SECRET: secret, "MCP_TOOL_TIMEOUT": WEEK}
        self.run, self._result = Program("Claude Code"), None
        self._signed_out = False
        try:
            await self.run.start(command, self.folder, surroundings(**env))
            await self.run.write(text, last=True)
            async for message in self.run.messages():
                if message.get("subtype") == "init":
                    self._began(message)
                    sent()
                else:
                    self._hear(message)
            await self._finish()
        finally:
            self.server.shut(secret)
            await self.run.close()

    def _began(self, message: dict) -> None:
        self.setup.session = str(message.get("session_id"))
        self.setup.folder = str(self.folder)
        self.setup.plan = message.get("apiKeySource") == "none"

    async def _finish(self) -> None:
        """Raises what went wrong, if anything did."""
        result = self._result or {}
        if self._signed_out:
            raise NotSignedIn(NOT_SIGNED_IN)
        why = await self.run.problems()
        if LOST in why:
            self.setup.begin_again()
            raise LostChat
        if not self._result:
            raise OutsideError(await self.run.ended())
        if result.get("is_error") and result.get("terminal_reason") != "abort":
            said = result.get("result") or why or "It did not say why."
            raise OutsideError(f"Claude Code could not go on: {said}")

    # --- what it says ---------------------------------------------------------

    def _hear(self, message: dict) -> None:
        kind = message.get("type")
        if kind == "result":
            self._result = message
            if isinstance(cost := message.get("total_cost_usd"), int | float):
                self.to.costs(float(cost))
        elif kind == "assistant":
            self._signed_out |= message.get("error") == "authentication_failed"
            self._say_parts(message)
        elif kind == "user":
            self._results(message)
        elif message.get("subtype") == "compact_boundary":
            self.to.summarized()
        elif message.get("subtype") == "api_retry":
            self.to.waits("Claude Code waits for its provider and tries again")

    def _say_parts(self, message: dict) -> None:
        inner = message.get("parent_tool_use_id")  # of a helper of its own
        for part in message.get("message", {}).get("content", []):
            if part.get("type") == "text" and not inner:
                if not self._signed_out:
                    self.to.words(part["text"])
            elif part.get("type") == "tool_use":
                given = part.get("input") or {}
                self.to.began(act_of(part["id"], part["name"], given))

    def _results(self, message: dict) -> None:
        content = message.get("message", {}).get("content", [])
        for part in content if isinstance(content, list) else []:
            if part.get("type") == "tool_result":
                ok = not part.get("is_error")
                text = _plain(part.get("content"))
                self.to.ended(part.get("tool_use_id", ""), ok, text)

    async def _wants(self, tool: str, given: dict, number: str) -> str | None:
        return await self.to.wants(act_of(number, tool, given))

    async def stop(self) -> None:
        if self.run:
            await self.run.interrupt(4)
            await self.run.close(0.1)

    async def close(self) -> None:
        await self.stop()
