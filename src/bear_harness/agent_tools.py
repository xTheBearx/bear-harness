"""Register and run approved tools. Keep large results available by ID."""

from __future__ import annotations

from dataclasses import dataclass

from .agent_request import shares, shorten
from .hdl import Look
from .protocol import CLOSING, Call, is_sample
from .record import first_sentence, note
from .tools import Tool, ToolError, check_args, numbered, pick_lines

KEPT = 10  # long results the AI can still look into
# What changes the project, so that a message may be about it.
ACTS = ("edit_file", "write_file", "run_command")
NOTE = 330  # room for what is said about a cut result
_TASK = {"take": "Take task", "done": "Finish task", "free": "Give back task"}


def describe(call: Call) -> str:
    """One line saying what a call did, for the activity list."""
    a = {k: " ".join(str(v).split())[:80] for k, v in call.args.items()}
    return {
        "list_files": f"List {a.get('path', 'project files')}",
        "read_file": f"Read {a.get('path')}",
        "search_files": f'Search for "{a.get("text")}"',
        "edit_file": f"Change {a.get('path')}",
        "write_file": f"Write {a.get('path')}",
        "run_command": f"Run {a.get('command')}",
        "read_output": f'Search earlier output for "{a["text"]}"'
        if a.get("text")
        else "Read more of the output",
        "check_hdl": f"Check {a.get('files', 'all VHDL and Verilog files')}",
        "run_test": f"Simulate {a.get('top')}",
        "list_agents": "List the other agents",
        "send_message": f"Write to {a.get('to')}",
        "hand_over": f"Hand the work over to {a.get('to')}",
        "tell_room": "Tell the room",
        "list_tasks": "Look at the task list",
        "add_task": f"Add a task: {a.get('text')}",
        "set_task": f"{_TASK.get(a.get('state'), 'Change')} {a.get('id')}",
        "answer_message": f"Answer message m{a.get('id')}",
        "look_in_copy": f"Look at {a.get('path', 'the files')} in the copy of "
        f"{a.get('agent')}",
        "copy_changes": f"See what {a.get('agent')} changed in its copy",
    }.get(call.name, f"Use {call.name[:80]}")


@dataclass(frozen=True)
class _OutputWindow:
    start: int = 1
    count: int = 0
    text: str = ""
    context: int = 2


class AgentTools:
    """Local and remote tool execution for one agent."""

    def _register_output(self) -> None:
        self.tools["read_output"] = Tool(
            "read_output",
            "See or search a result that was cut.",
            {
                "id": "its number",
                "start?": "first line",
                "count?": "number of lines",
                "text?": "text to find",
                "context?": "lines around each",
            },
            self._read_output,
            listed=False,
        )

    def _register_mcp(self) -> None:
        if self.mcp.tools:
            extra = Tool(
                "describe_tool",
                "Show the arguments of an MCP tool. Use it before calling one.",
                {"name": "full MCP tool name"},
                self._describe,
            )
            more = Tool(
                "list_mcp_tools", "List all MCP tools.", {}, self._list_mcp
            )
            self.tools |= {extra.name: extra, more.name: more}

    def _keep(self, text: str) -> int:
        """Put a long result away for read_output. Returns its number."""
        number = next(self._numbers)
        self._outputs[number] = text
        self._outputs.pop(number - KEPT, None)
        return number

    async def _describe(self, name: str) -> str:
        return self.mcp.describe(name)

    async def _read_output(self, id: int, **options) -> str:
        selection = _OutputWindow(**options)
        start, count = selection.start, selection.count
        text, context = selection.text, selection.context
        if id not in self._outputs:
            raise ToolError(
                f"Output {id} is no longer kept. Run the command again."
            )
        lines = self._outputs[id].split("\n")
        if text:
            found, hits = pick_lines(
                lines, lambda s: text.casefold() in s.casefold(), context
            )
            return (
                f"{hits} matches in {len(lines)} lines:\n{found}"
                if hits
                else "No matches."
            )
        first = max(start, 1)
        part = (
            lines[first - 1 : first - 1 + count]
            if count > 0
            else lines[first - 1 :]
        )
        return numbered(f"output {id}", first, part, len(lines))

    async def _run_all(self, calls: list[Call]) -> str:
        calls, dropped = calls[:10], calls[10:]
        before = await self._look_before(calls)
        self.files.saved.clear()
        results, back = await self._run_each(calls)
        checked = await self._check_saved(before)
        news = "\n\n".join(self._team_note())
        *room, for_check = shares(
            [len(r) for r in (*results, checked)],
            self.chat.site.max_chars
            - 300
            - len(news)
            - (100 + NOTE) * (len(calls) + bool(checked)),
        )
        parts = self._results(calls, results, room)
        if checked:
            parts.append(
                f"Compile check of what you changed:\n"
                f"{shorten(checked, for_check)}"
            )
        if back:
            parts.append(back)
        if dropped:
            parts.append(
                f"{len(dropped)} further calls were not run: at most 10 "
                f"per reply."
            )
        news = f"News for you:\n{news}" if news else ""
        return "\n\n".join(filter(None, (*parts, news, CLOSING)))

    async def _run_each(self, calls: list[Call]) -> tuple[list[str], str]:
        """The results, and what to say of messages that did not go out."""
        self.failed, back, results = "", "", []
        for call in calls:
            results.append(await self._run(call))
            if not self.failed and self._broke(call, results[-1]):
                self.failed = call.name
                back = self._take_back()
        return results, back

    def _broke(self, call: Call, result: str) -> bool:
        """Whether something that changes the project did not work."""
        if call.name not in (*ACTS, *self.mcp.tools):
            return False
        code = result.startswith("Exit code ")
        return result.startswith("Error: ") or (
            code and not result.startswith("Exit code 0\n")
        )

    def _results(self, calls, results, room) -> list[str]:
        parts = []
        for number, (call, result, share) in enumerate(
            zip(calls, results, room, strict=True), 1
        ):
            kept = 0
            if len(result) > share and (
                call.name == "run_command" or call.name in self.mcp.tools
            ):
                kept = self._keep(result)
            parts.append(
                f"Result {number}, {call.name[:60]}:\n"
                f"{shorten(result, share, kept)}"
            )
        return parts

    async def _look_before(self, calls: list[Call]) -> Look | None:
        """Snapshot diagnostics so edited HDL files show only new errors."""
        if not (self.hdl and self.hdl.settings.check_edits):
            return None
        names = self._changed_paths(calls)
        try:
            return await self.hdl.look(names) if names else None
        except (ToolError, OSError):
            return None

    def _changed_paths(self, calls: list[Call]) -> list[str]:
        names = []
        for call in calls:
            path = call.args.get("path")
            if call.name in ("edit_file", "write_file") and isinstance(
                path, str
            ):
                try:
                    names.append(self.files._resolve(path)[1].as_posix())
                except (ToolError, OSError):
                    pass  # the call will say so
        return [n for n in dict.fromkeys(names) if self.hdl.is_hdl(n)]

    async def _check_saved(self, before: Look | None) -> str:
        """Compile the HDL files that were just changed. Empty if there are
        none."""
        if not (self.hdl and self.hdl.settings.check_edits):
            return ""
        names = [
            n for n in dict.fromkeys(self.files.saved) if self.hdl.is_hdl(n)
        ]
        if not names:
            return ""
        what = f"Check {', '.join(names)}"
        try:
            text, errors = self.hdl.report(
                names, await self.hdl.look(names, before), before
            )
        except (ToolError, OSError) as e:
            note("tool", f"changed files not checked: {first_sentence(str(e))}")
            self.ui.activity(what, str(e), ok=False)
            return f"It could not be done. {e}"
        note("tool", f"changed files checked: {errors} errors", text)
        self.ui.activity(
            what if errors else f"{what}: {text.partition('.')[0]}",
            text,
            ok=not errors,
        )
        return text

    def _check_turn(self, call: Call) -> None:
        others = ("start_agent", "stop_agent", "hand_over")
        if self.only_answer and call.name in (*ACTS, *others):
            raise ToolError(
                "Nothing was done. Only answer the question for now: I ask "
                "several agents and then go on with one answer."
            )

    async def _run(self, call: Call) -> str:
        try:
            self._check_call(call)
            self._check_turn(call)
            if call.name in self.mcp.tools:
                args = (call.name, call.args, self.ui, self.outside_note)
                result = await self.mcp.call(*args)
                note("tool", f"MCP {call.name}: {len(result)} characters")
                self.ui.activity(describe(call), result)
                return result
            tool = self.tools.get(call.name)
            if not tool:
                raise ToolError(
                    f"No tool named {call.name}. Tools: {', '.join(self.tools)}"
                )
            check_args(tool, call.args)
            result = await tool.run(**call.args)
            note(
                "tool", f"{call.name}: {len(result)} characters", f"{call.args}"
            )
            passed = call.name != "run_test" or result.startswith("PASSED")
            done = ": passed" if call.name == "run_test" and passed else ""
            if not tool.quiet:
                self.ui.activity(describe(call) + done, result, ok=passed)
            return result
        except (ToolError, OSError) as e:
            self._note_failure(call, e)
            self.ui.activity(describe(call), str(e), ok=False)
            return f"Error: {e}"

    @staticmethod
    def _check_call(call: Call) -> None:
        if call.error:
            raise ToolError(call.error)
        if is_sample(call):
            raise ToolError(
                "That was the sample from the instructions, so it was "
                "not run. Write a call "
                "for the user's request, with its real file name and text."
            )

    def _note_failure(self, call: Call, e: Exception) -> None:
        if call.name in self.mcp.tools or not isinstance(e, ToolError):
            why = type(e).__name__  # not the program's own words
        else:
            why = first_sentence(str(e))
            for key, value in call.args.items():
                if isinstance(value, str) and value.strip():
                    why = why.replace(value, f"<{key}>")
        note("tool", f"{call.name[:60]} failed: {why}", f"{e}\n{call.args}")
