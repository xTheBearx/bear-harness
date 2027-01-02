"""The tools of an agent for its room: the task list, and words to all.

A room is a lead and the agents under it. Each agent knows its own lead and
the agents it leads, so the tools need no name of a room.
"""

from __future__ import annotations

from .task_files import claim
from .tool_catalog import Tool

ROOM = """\
{lists} Use these tools for that:
{tools}"""
PINNED = """\
What I pinned for the room of {lead}. It counts for all work there:
{note}"""


class AgentRoom:
    """Part of an agent. ``mailbox`` is its way to the others."""

    def _join_room(self) -> None:
        self._room_tools = self._for_all()
        self._list_tool = Tool(
            "add_task",
            "Put a task on your own list, for the agents under you.",
            {
                "text": "raw, what to do, in a few sentences",
                "files?": "the files and folders it is about, with commas "
                "between them",
            },
            self._add_task,
        )
        for tool in (*self._room_tools, self._list_tool):
            tool.listed = False  # the note about its place has them
            self.tools[tool.name] = tool

    def _for_all(self) -> list[Tool]:
        return [
            Tool("list_tasks", "See your task lists.", {}, self._tasks),
            Tool(
                "set_task",
                "Take a task, say that it is done, or set it free.",
                {
                    "id": "its number",
                    "state": "take, done or free",
                    "result?": "raw, what came of it, if it is done",
                    "files?": "if you take it: all files and folders you will "
                    "change, with commas between them. Take it again if that "
                    "changes",
                },
                self._set_task,
            ),
            Tool(
                "tell_room",
                "Tell your lead and the agents beside and under you something "
                "they should know. They read it with their next message and "
                "do not answer.",
                {"text": "raw, what they should know"},
                self._tell_room,
                quiet=True,
            ),
        ]

    def _room_note(self, lead: str, leads: bool) -> str:
        """What it is told of its lists. Empty for one without a room."""
        if not lead and not leads:
            return ""
        whose = [f"{lead} keeps a task list for you"] if lead else []
        whose += ["You keep a task list for the agents under you"] * leads
        tools = [*([self._list_tool] if leads else []), *self._room_tools]
        note = ROOM.format(
            lists=". ".join(whose) + ".",
            tools="\n".join(map(self._tool_line, tools)),
        )
        pinned = [PINNED.format(**one) for one in self.mailbox.pinned()]
        return "\n".join([note, *pinned])

    async def _tasks(self) -> str:
        return self.mailbox.tasks.read(self.mailbox.name)

    async def _add_task(self, text: str, files: str = "") -> str:
        files = claim(files, self.files._resolve)
        return self.mailbox.tasks.add_own(self.mailbox.name, text, files)

    async def _set_task(
        self, id: int, state: str, result: str = "", files: str = ""
    ) -> str:
        taken = state == "take"
        text = claim(files, self.files._resolve) if taken else result
        return self.mailbox.tasks.set_state(self.mailbox.name, id, state, text)

    async def _tell_room(self, text: str) -> str:
        return self.mailbox.tell_room(text)
