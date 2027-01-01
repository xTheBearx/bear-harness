"""Declare project tools and validate arguments from a chat reply."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

NUMBERS = {"start", "count", "timeout", "context", "id"}


class ToolError(Exception):
    """A problem to report back to the AI."""


@dataclass
class Tool:
    name: str
    description: str
    # A trailing "?" marks an optional parameter.
    params: dict[str, str]
    run: Callable[..., Awaitable[str]]
    listed: bool = (
        True  # False for one the AI is told about only when it is of use
    )
    quiet: bool = False  # True for one that shows what it did by itself


def _argument(tool: Tool, key: str, value: object) -> int | bool | str:
    """Convert textual numbers and switches without treating True as one."""
    if key in NUMBERS:
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        error = f"{tool.name}: {key} must be an integer"
        if isinstance(value, str) and value.strip().isdecimal():
            try:
                return int(value)
            except ValueError as exc:
                # Python can limit the number of digits accepted by int().
                raise ToolError(error) from exc
        raise ToolError(error)
    if key == "regex":
        switch = str(value).casefold()
        if switch in ("true", "false", "1", "0"):
            return switch in ("true", "1")
        raise ToolError(f"{tool.name}: {key} must be a bool")
    if isinstance(value, str):
        return value
    raise ToolError(f"{tool.name}: {key} must be a str")


def _check_names(tool: Tool, args: dict) -> None:
    known = {p.rstrip("?") for p in tool.params}
    missing = [p for p in tool.params if not p.endswith("?") and p not in args]
    unknown = [a for a in args if a not in known]
    errors = [f"missing argument {m}" for m in missing]
    errors.extend(f"unknown argument {u}" for u in unknown)
    if errors:
        raise ToolError(f"{tool.name}: " + "; ".join(errors))


def check_args(tool: Tool, args: dict) -> None:
    """Check names and normalize numeric and boolean arguments in place."""
    _check_names(tool, args)
    for key, value in args.items():
        args[key] = _argument(tool, key, value)


def project_tools(project) -> list[Tool]:
    """Bind the project tools in the same order as the initial instructions."""
    return [
        *_reading(project),
        _search(project),
        *_writing(project),
        _command(project),
    ]


def _reading(project) -> list[Tool]:
    return [
        Tool(
            "list_files",
            "List files under a folder.",
            {
                "path?": "folder, default the project",
                "files?": "name patterns, e.g. *.xdc",
            },
            project.list_files,
        ),
        Tool(
            "read_file",
            "Read a text file, or part of one.",
            {
                "path": "file",
                "start?": "first line, from 1",
                "count?": "number of lines",
            },
            project.read_file,
        ),
    ]


def _search(project) -> Tool:
    return Tool(
        "search_files",
        "Find lines by text or pattern, ignoring case.",
        {
            "text": "raw, what to find",
            "path?": "folder or file",
            "files?": "name patterns, e.g. *.vhd, *.v",
            "context?": "lines around each",
            "regex?": "true if text is a regular expression",
        },
        project.search_files,
    )


def _writing(project) -> list[Tool]:
    return [
        Tool(
            "edit_file",
            "Change part of an existing file. The old text must occur "
            "just once.",
            {
                "path": "file",
                "old": "raw, whole lines as they are now",
                "new": "raw, the replacement",
            },
            project.edit_file,
        ),
        Tool(
            "write_file",
            "Create a new file, or replace all of an existing one.",
            {"path": "file", "content": "raw, the full text"},
            project.write_file,
        ),
    ]


def _command(project) -> Tool:
    return Tool(
        "run_command",
        "Run a shell command in the project folder.",
        {
            "command": "raw, the command",
            "timeout?": "seconds, default 120",
        },
        project.run_command,
    )
