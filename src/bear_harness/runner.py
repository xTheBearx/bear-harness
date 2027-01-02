"""Run the turns of one chat and hold what they wait for."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

from .agent import Agent
from .agent_mail import Mailbox
from .chat import Chat
from .driver import BrowserError, Driver, PageBusy
from .hdl import HdlSettings
from .mcp_client import McpTools
from .protocol import TEST_MESSAGE, prose
from .record import note
from .seen_files import SeenFiles
from .tools import ProjectTools, ToolError


@dataclass
class Approval:
    id: int
    title: str
    detail: str
    can_always: bool
    change: tuple[Path, str, str] | None  # file, text before, text after


@dataclass
class Workspace:
    """What the agents of a project share."""

    project: Path
    mcp: McpTools
    hdl: HdlSettings | None
    writers: dict[str, SeenFiles] = field(default_factory=dict)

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
            self._fail("Stopped.")
        except BrowserError as e:
            problem = "after the problem"
            self._fail(str(e))
        except ToolError:
            problem = "after the problem"
            raise
        finally:
            self._finish(problem)

    async def _answering(self, work: Callable[[], Awaitable[None]]) -> None:
        """Do a turn, and let agents who asked for it know how it ended."""
        post, me = self.backend.post, self.driver
        try:
            await work()
        except asyncio.CancelledError:
            post.broke(me, "", stopped=True)
            raise
        except Exception as e:
            post.broke(me, str(e) or type(e).__name__, stopped=False)
            raise
        post.finished(me, self.agent.last if self.agent else "")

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
            self.backend.changed.emit(changes, self.driver)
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

    def stop(self) -> None:
        if self.turn:
            self.turn.cancel()

    # What the chat and the tools say

    def _fail(self, text: str) -> None:
        self.backend.post.keep(self.driver, "problem", text)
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

    async def approve(
        self,
        title: str,
        detail: str = "",
        always_key: str = "",
        change: tuple | None = None,
    ) -> str | None:
        """Ask the user. Returns None if allowed, else the message for the
        AI."""
        if always_key and always_key in self._always:
            return None
        approval = Approval(
            self.backend.next_id(), title, detail, bool(always_key), change
        )
        future = asyncio.get_running_loop().create_future()
        self._pending = (approval.id, future, always_key)
        self.backend.asked.emit(approval, self.driver)
        note("approval", "asked", f"{title}\n{detail}")
        try:
            refusal = await future
            note(
                "approval", "declined" if refusal else "allowed", refusal or ""
            )
            return refusal
        finally:
            self._pending = None
            self.backend.answered.emit(self.driver)

    def settle(
        self, approval_id: int, refusal: str | None, always: bool = False
    ) -> None:
        # The id makes sure a late click never answers a newer question or the
        # question of another chat.
        if not self._pending or self._pending[0] != approval_id:
            return
        _, future, key = self._pending
        if always:
            self._always.add(key)
        if not future.done():
            future.set_result(refusal)
