"""Tools to look into the copy of another agent. They change nothing."""

from __future__ import annotations

import asyncio
from pathlib import Path

from .project_copy import ProjectCopy
from .tool_catalog import Tool, ToolError
from .tool_search import is_secret
from .tools import ProjectTools


class CopyLook:
    """Part of an agent."""

    def _looking(self) -> list[Tool]:
        who = 'the name of an agent, or "project" for the project itself'
        return [
            Tool(
                "look_in_copy",
                "List, read or search files in the copy of another agent.",
                {
                    "agent": who,
                    "path?": "a file to read, or a folder to list",
                    "text?": "text to find, in place of reading",
                    "start?": "first line",
                    "count?": "number of lines",
                },
                self._look,
                listed=False,
            ),
            Tool(
                "copy_changes",
                "See what an agent changed in its copy, as a diff.",
                {"agent": "its name", "files?": "names with commas between"},
                self._changes_of,
                listed=False,
            ),
        ]

    # --- the tools ------------------------------------------------------------

    def _copy_of(self, name: str) -> ProjectCopy:
        box = self.mailbox
        member = box.post.member(name) if box else None
        if not member:
            raise ToolError(f"There is no agent named {name}.")
        if member.name == box.name:
            raise ToolError("That is you. Use read_file for your own files.")
        copy = box.post.backend.copies.find(member.copy)
        if not copy:
            raise ToolError(
                f"{member.name} has no copy of its own now. What it changed "
                'is in the project itself, which you can name as "project".'
            )
        return copy

    async def _look(self, agent: str, path: str = ".", **part) -> str:
        whole = agent.strip().casefold() == "project"
        root = self.project if whole else self._copy_of(agent).root
        files = ProjectTools(root, self.ui)
        if text := part.pop("text", ""):
            return await files.search_files(text, path)
        if (root / path).is_dir():
            return await files.list_files(path)
        return await files.read_file(path, **part)

    async def _changes_of(self, agent: str, files: str = "") -> str:
        copy = self._copy_of(agent)
        items = await asyncio.to_thread(copy.review)
        wanted = set(map(str.strip, files.split(",")))
        names = {i.name for i in items if not files or i.name in wanted}
        secret = {n for n in names if is_secret(Path(n))}
        if not names:
            return "It changed nothing that is not in the project already."
        parts = []
        if shown := sorted(names - secret):
            parts.append(await asyncio.to_thread(copy.patch, shown))
        if secret:
            parts.append(
                "Not shown, as they may hold secrets: "
                f"{', '.join(sorted(secret))}. Use look_in_copy to ask for one."
            )
        return "\n".join(parts)
