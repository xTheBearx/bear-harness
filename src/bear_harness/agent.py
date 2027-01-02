"""Send requests, run approved tools and return the results to the chat."""

from __future__ import annotations

import itertools
import platform
from dataclasses import InitVar, dataclass
from pathlib import Path
from typing import Any

from .agent_brief import AgentBrief
from .agent_copy import AgentCopy
from .agent_mail import AgentMail
from .agent_request import RequestBuilder
from .agent_request import shares as shares
from .agent_request import shorten as shorten
from .agent_tools import AgentTools
from .agent_tools import describe as describe
from .approvals import Ask
from .attach import Part
from .chat import Reply
from .hdl import Hdl, HdlSettings
from .mcp_client import McpTools
from .outside_process import NotSignedIn
from .outside_talk import LostChat
from .protocol import (
    ASKED,
    ASKED_BY_AGENT,
    ATTACHED,
    GO_ON,
    IN_PANEL,
    INSTRUCTIONS,
    KNOW_FIRST,
    NOT_SHOWN,
    WITH_OWN_TOOLS,
    Call,
    parse_reply,
    promises,
    prose,
    unread,
)
from .record import note
from .seen_files import SeenFiles
from .tools import ProjectTools, ToolError

MAX_STEPS = 25


@dataclass(eq=False, repr=False)
class Agent(RequestBuilder, AgentTools, AgentMail, AgentCopy, AgentBrief):
    """Coordinate a chat, its project tools and optional HDL checks."""

    chat: Any
    mcp: McpTools
    project: Path
    ui: Any
    hdl: InitVar[HdlSettings | None] = None
    seen: InitVar[SeenFiles | None] = None

    def __post_init__(
        self, hdl: HdlSettings | None, seen: SeenFiles | None
    ) -> None:
        self.tools, self._hdl_settings = {}, hdl
        self._shared = seen or SeenFiles()
        self._register_output()
        self.sent = (
            False  # whether the request being worked on has reached the website
        )
        self.chat.only_answer = False  # whether this turn may change nothing
        self.role = self._told_role = ""  # what this AI is told of itself
        self.reminder = ""  # instead of that, if an earlier chat is gone
        self._outputs: dict[int, str] = {}
        self._numbers = itertools.count(1)
        self._showing: dict[str, str] = {}
        self._work_on(ProjectTools(self.project, self.ui, self._shared))
        self._register_mcp()

    def _work_on(self, files: ProjectTools) -> None:
        """Let the tools read and change these files."""
        self.files, hdl = files, self._hdl_settings
        self.hdl = Hdl(hdl, files, self.ui, self._keep) if hdl else None
        # An outside agent has its own tools for files and commands.
        mine = [] if self.chat.own_tools else files.all()
        tools = mine + (self.hdl.tools() if self.hdl else [])
        self.tools |= {t.name: t for t in tools}

    async def turn(self, request: str, parts: list[Part] | None = None) -> None:
        """Send the request with any attachments, then process the replies."""
        self.chat.only_answer = False
        await self._turn(request, parts or [])

    async def _turn(self, request: str, parts: list[Part] | None) -> None:
        """Without a list of parts, no file that is named goes along."""
        self.sent, self.wrote, self.last = False, False, ""
        await self.catch_up()
        await self.chat.get_ready(self.files)
        try:
            await self._deliver(request, parts)
        except LostChat:  # it has to be told again who it is
            await self._deliver(request, parts)
        if self.mailbox:
            self.mailbox.sent(self.chat.site)
        known, self.sent = self.chat.introduced, True
        self.chat.introduced = True
        self._told_role = self.role
        self._briefed()
        self._knows()
        if self.mailbox and not known:
            self.mailbox.met()
        self.chat.shown |= self._showing
        for change in self.chat.switched:
            change.told = change.undone
        self.chat.switched.clear()
        try:
            await self.resume()
        except NotSignedIn:
            self.sent = False  # nobody has read it
            raise

    async def _deliver(self, request: str, parts: list[Part] | None) -> None:
        """Put the request together and hand it over."""
        heading = ASKED_BY_AGENT if parts is None else ASKED
        message = self._message(request, heading)
        room = self.chat.site.max_chars - len(message) - 100
        self._showing = {}
        if parts is not None and (
            attached := await self._attached(request, parts, room)
        ):
            message += f"\n\n{ATTACHED}\n\n{attached}"
        await self._hand_over(message)

    def _message(self, request: str, heading: str = ASKED) -> str:
        """The request with what the AI has to know first."""
        limit = self.chat.site.max_chars
        again = self._brief_again()
        message = self._with_notes(request, heading, again)
        if again and self.chat.introduced and len(message) > limit:
            self._brief_later()
            message = self._with_notes(request, heading, False)
        if not self.chat.introduced:
            own = self.chat.own_tools
            message = (WITH_OWN_TOOLS if own else INSTRUCTIONS).format(
                system=platform.system(),
                tools=self._tool_list(limit // 3),
                request=message,
            )
        if len(message) > limit:
            raise ToolError(
                f"That message is too long for this site ({len(message)} "
                f"of {limit} characters). "
                "Put the text in a file and ask the AI to read it."
            )
        return message

    def _with_notes(self, request: str, heading: str, again: bool) -> str:
        """What Bear Harness says and the request, each under a heading."""
        notes = self._notes(again)
        if notes:
            notes[0] = f"{KNOW_FIRST}\n{notes[0]}"
        elif self.chat.introduced:
            return request
        return "\n\n".join([*notes, f"{heading}\n{request}"])

    async def _hand_over(self, message: str) -> None:
        try:
            await self.chat.send(message)
        except BaseException:
            self.chat.take_back()
            raise

    async def resume(self, reply: Reply | None = None) -> None:
        """Process the given reply or wait for the one on the page."""
        step, asked = 0, False
        # Accept an answer the user obtained directly without prompting again.
        may_ask = not reply
        while True:
            reply = reply or await self.chat.wait_reply()
            calls = parse_reply(reply.text, reply.blocks)
            shown = self._report(reply, calls, step)
            what, message = ("", "") if calls else self._stuck(reply, shown)
            if message:
                note("turn", f"the AI {what}")
            if message and may_ask:
                self.ui.activity(
                    f"It {what}, so it is asked to do it now", message
                )
                may_ask, asked, reply = False, True, None
                await self.chat.send(message)
                continue
            if not calls:
                await self._finish(asked, message, shown)
                return
            may_ask, asked, reply = True, False, None
            step += 1
            if await self._stop(step):
                if self.mailbox:
                    self.mailbox.cut()
                return
            await self.chat.send(await self._run_all(calls))
            self._knows()

    async def _finish(self, asked: bool, message: str, shown: str) -> None:
        await self.chat.rest()
        if asked and message:
            raise ToolError(self._gave_up(message, shown))

    async def _stop(self, step: int) -> bool:
        if step % MAX_STEPS:
            return False
        return bool(
            # Only the user can let an agent go on for long, not its lead.
            await self.ui.approve(
                Ask(f"The AI has used tools {step} times in a row. Keep going?")
            )
        )

    def _report(self, reply: Reply, calls: list[Call], step: int) -> str:
        asked_for = ", ".join(
            c.name[:60] + " (unreadable)" * bool(c.error) for c in calls
        )
        note(
            "turn",
            f"step {step + 1}: the reply asks for {asked_for or 'no tool'}",
        )
        if reply.other:
            found = "Found another answer on the page"
            if calls:  # the results have to go to the AI that asked for them
                found += (
                    ". If the page offers to continue with that answer, "
                    "press that now"
                )
            self.ui.activity(found, reply.text)
        if shown := prose(reply.text):
            self.ui.say(shown)
            self.last = shown
        return shown

    def _stuck(self, reply: Reply, shown: str) -> tuple[str, str]:
        """What is wrong with a reply without a tool call that seems to need
        one, and what to
        tell the AI. Both are empty if nothing is."""
        if self.chat.own_tools:
            return "", ""  # it works in steps of its own, and then it is done
        if reply.panel:
            return "put its answer in a side panel of the website", IN_PANEL
        if any(map(unread, (reply.text, *reply.blocks))):
            return (
                "wrote text that the website does not show in full",
                NOT_SHOWN,
            )
        if self.wrote:
            return "", ""  # it may wait for the answer of another agent
        if not shown:
            return "gave an empty answer", GO_ON
        if promises(shown):
            return "only said what it will do", GO_ON
        return "", ""

    @staticmethod
    def _gave_up(message: str, shown: str) -> str:
        if message == IN_PANEL:
            return (
                "The AI keeps writing in a side panel of the website, and "
                "nothing there reaches "
                "your project. Turn that feature off on the website (it "
                "may be called canvas or "
                "artifacts), or try again in a new chat."
            )
        if message == NOT_SHOWN:
            return (
                "The website does not show all of the AI's text. Ask for "
                "smaller changes."
            )
        what = (
            "says what it will do, but does not do it"
            if shown
            else "answers nothing"
        )
        return (
            f"The AI {what}, even when asked again. Try again in a new "
            f"chat, or choose a stronger "
            "model on the website."
        )
