"""The tools of an agent for its room: the task list, and words to all.

A room is a lead and the agents under it. Each agent knows its own lead and
the agents it leads, so the tools need no name of a room.
"""

from __future__ import annotations

from .tool_catalog import Tool

ROOM = """\
{lists} Use these tools for that:
{tools}"""


class AgentRoom:
    """Part of an agent. ``mailbox`` is its way to the others."""

    def _join_room(self) -> None:
        self._room_tools = self._for_all()
        self._list_tool = Tool(
            "add_task",
            "Put a task on your own list, for the agents under you.",
            {"text": "raw, what to do, in a few sentences"},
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
        return ROOM.format(
            lists=". ".join(whose) + ".",
            tools="\n".join(map(self._tool_line, tools)),
        )

    async def _tasks(self) -> str:
        return self.mailbox.tasks.read(self.mailbox.name)

    async def _add_task(self, text: str) -> str:
        return self.mailbox.tasks.add_own(self.mailbox.name, text)

    async def _set_task(self, id: int, state: str, result: str = "") -> str:
        name = self.mailbox.name
        return self.mailbox.tasks.set_state(name, id, state, result)

    async def _tell_room(self, text: str) -> str:
        return self.mailbox.tell_room(text)
