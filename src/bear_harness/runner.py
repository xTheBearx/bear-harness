"""Run the turns of one chat and hold what they wait for."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

from .agent import Agent
from .agent_mail import Mailbox
from .approvals import Ask
from .approvals import Verdict as Verdict
from .chat import Chat
from .copy_desk import Seat
from .driver import BrowserError, Driver, PageBusy
from .hdl import HdlSettings
from .mcp_client import McpTools
from .protocol import TEST_MESSAGE, prose
from .record import note
from .seen_files import SeenFiles
from .tools import ProjectTools, ToolError
from .turn_ends import USER


@dataclass
class Approval:
    id: int
    title: str
    detail: str
    can_always: bool
    change: tuple[Path, str, str] | None  # file, text before, text after
    kind: str = "user"  # of approvals.KINDS
    decider: str = ""  # the lead that decides; empty for the user
    note: str = ""  # why it comes to the user after all


@dataclass
class Workspace:
    """What the agents of a project share."""

    project: Path
    mcp: McpTools
    hdl: HdlSettings | None
    writers: dict[str, SeenFiles] = field(default_factory=dict)

    def forget(self, names: list[str]) -> None:
        """These files were changed by nobody who works here, so they have to
        be read before they are replaced."""
        self.writers |= dict.fromkeys(names, SeenFiles())

    def agent(self, chat: Chat, ui) -> Agent:
        seen = SeenFiles(self.writers)
        return Agent(chat, self.mcp, self.project, ui, self.hdl, seen)

    def names(self) -> list[str]:
        return ProjectTools(self.project, None).names()


class Runner:
    """One chat with its agent.

    Chats run at the same time, each with one turn at most. A runner is the
    ``ui`` of its chat and tools, so all they say keeps the name of the chat.
    """

    def __init__(self, backend, driver: Driver | None) -> None:
        self.backend = backend
        self.driver = driver
        self.chat: Chat | None = None  # once the page is open
        self.agent: Agent | None = None  # once a request was made
        self.turn: asyncio.Task | None = None
        self.role = ""  # what the AI is told of itself
        self.reminder = ""  # and what, if it worked in an earlier chat
        self.seat: Seat | None = None  # its own copy of the project
        self._stopper = USER  # who stopped the last turn
        self._always: set[str] = set()
        self._pending: tuple[int, asyncio.Future, str] | None = None

    def renew(self) -> None:
        """Forget what belongs to an earlier project or conversation."""
        self.agent = None
        self._always.clear()
        self.backend.post.leave(self.driver)

    async def run(
        self, work: Callable[[], Awaitable[None]], needs_project: bool = True
    ) -> None:
        """Do a turn, unless there is one."""
        if self.turn:
            return
        self.turn = asyncio.current_task()
        self.backend.working.emit(True, self.driver)
        problem = ""
        try:
            await self._prepare(needs_project)
            await (self._answering(work) if needs_project else work())
        except asyncio.CancelledError:
            problem = "after Stop"
            lead = self._stopper != USER
            self._fail(f"{self._stopper} stopped it." if lead else "Stopped.")
        except BrowserError as e:
            problem = "after the problem"
            self._fail(str(e), getattr(e, "part", ""))
        except ToolError:
            problem = "after the problem"
            raise
        finally:
            self._finish(problem)

    async def _answering(self, work: Callable[[], Awaitable[None]]) -> None:
        """Do a turn, and let agents who asked for it know how it ended."""
        post, me = self.backend.post, self.driver
        try:
            await self._take_seat()
            await work()
        except asyncio.CancelledError:
            post.broke(me, "", self._stopper)
            raise
        except Exception as e:
            post.broke(me, str(e) or type(e).__name__)
            raise
        post.finished(me, self.agent.last if self.agent else "")

    async def _take_seat(self) -> None:
        """Work in the copy of this agent, or in the project itself."""
        seat, copies = self.seat, self.backend.copies
        copy = await copies.ready(seat, self) if seat else None
        self.agent.sit(copy)

    async def _prepare(self, needs_project: bool) -> None:
        # Finish any change of tab, site or project before the turn starts.
        async with self.backend.changing:
            pass
        workspace = self.backend.workspace
        if not self.chat or (needs_project and not workspace):
            raise BrowserError("The website is not ready yet.")
        if workspace and not self.agent:
            self.agent = workspace.agent(self.chat, self)
            self.agent.join(Mailbox(self.backend.post, self.driver))
        if self.agent:
            self.agent.role = self.role
            self.agent.reminder = self.reminder

    async def test(self) -> None:
        """Send a message that needs no tools and read the answer."""
        said = self.backend.tested
        try:
            await self.chat.send(TEST_MESSAGE)
            reply = await self.chat.wait_reply()
        except (BrowserError, PageBusy) as e:
            text = str(e) or "The page is still loading. Try again in a moment."
            said.emit(text, False, self.driver)
        except asyncio.CancelledError:
            said.emit("Stopped.", False, self.driver)
            raise
        else:
            text = prose(reply.text)
            self.activity("The test message was answered", text)
            said.emit(text, True, self.driver)

    def _finish(self, problem: str) -> None:
        self.turn = None
        note("turn", "over")
        if problem:
            self.backend.submit(self.describe_page(problem))
        if self.agent and (changes := self.agent.files.take_changes()):
            self.backend.post.keep_changes(self.driver, changes)
            self.backend.changed.emit(changes, self.driver)
        if self.seat:
            self.backend.copies.look(self.seat.id)
        self.backend.working.emit(False, self.driver)

    async def describe_page(self, why: str) -> None:
        """Put in the debug log how the page is built."""
        if not (chat := self.chat):
            return
        try:
            text = await asyncio.wait_for(chat.sketch(), 8)
        except (BrowserError, PageBusy, TimeoutError) as e:
            text = f"not possible: {type(e).__name__}"
        note("page", f"{chat.site.name}, {why}: {text}")

    def stop(self, who: str = USER) -> None:
        if self.turn:
            self._stopper = who
            self.turn.cancel()

    # What the chat and the tools say

    def _fail(self, text: str, part: str = "") -> None:
        """``part`` is what the user can pick on the page to go on."""
        self.backend.post.keep(self.driver, "problem", text)
        if part:
            note("error", f"{part} was not found", text)
            self.backend.missing.emit(part, text, self.driver)
        else:
            self.backend.fail(text, True, self.driver)

    def error(self, text: str) -> None:
        self.backend.fail(text, False, self.driver)

    def say(self, text: str) -> None:
        self.backend.post.keep(self.driver, "said", text)
        self.backend.said.emit(text, self.driver)

    def activity(self, text: str, result: str, ok: bool = True) -> None:
        self.backend.post.keep(self.driver, "did" if ok else "failed", text)
        self.backend.did.emit(text, result, ok, self.driver)

    def hint(self, text: str) -> None:
        note("status", text)
        self.backend.hinted.emit(text, self.driver)

    def press_send(self, wanted: bool, name: str = "") -> None:
        self.backend.post.moved(self.driver, "page" if wanted else "sent")
        self.backend.send_wanted.emit(wanted, name, self.driver)

    def copy(self, text: str) -> None:
        self.backend.copied.emit(text, self.driver)

    def want_copied(self, wanted: bool) -> None:
        self.backend.copied_wanted.emit(wanted, self.driver)

    def found(self) -> None:
        self.backend.found(self.chat)

    def spent(self) -> None:
        self.backend.spent.emit()

    # Approvals

    async def approve(self, ask: Ask) -> str | None:
        """Ask the user, or the lead that may decide. Returns None if allowed,
        else the message for the AI."""
        if ask.always_key and ask.always_key in self._always:
            return None
        approval = Approval(
            self.backend.next_id(),
            ask.title,
            ask.detail,
            bool(ask.always_key),
            ask.change,
            ask.kind,
        )
        future = asyncio.get_running_loop().create_future()
        self._pending = (approval.id, future, ask.always_key)
        note("approval", "asked", f"{ask.title}\n{ask.detail}")
        verdict, desk = None, self.backend.post.desk
        try:
            desk.open(self, approval)
            verdict = await future
            note(
                "approval",
                "declined" if verdict.refusal else "allowed",
                verdict.refusal or "",
            )
            return verdict.refusal
        finally:
            self._pending = None
            desk.close(approval, verdict)
            self.backend.answered.emit(self.driver)

    def settle(
        self,
        approval_id: int,
        verdict: Verdict,
        always: bool = False,
    ) -> None:
        # The id makes sure a late click never answers a newer question or the
        # question of another chat.
        if not self._pending or self._pending[0] != approval_id:
            return
        _, future, key = self._pending
        if always:
            self._always.add(key)
        if not future.done():
            future.set_result(verdict)
