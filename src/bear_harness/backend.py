"""The background thread: runs the AI's turn, MCP servers and the browser logic.

The window calls the public methods; answers come back as Qt signals.
"""

from __future__ import annotations

import asyncio
import copy
import itertools
import threading
from pathlib import Path

from .agent import Agent
from .backend_bridge import Approval as Approval
from .backend_bridge import BackendBridge
from .chat import Chat
from .driver import (
    BrowserError,
    Driver,
    PageBusy,
    TabClosed,
    WindowDriver,
)
from .hdl import HdlSettings, has_server, program_version
from .mcp_client import McpTools
from .paste import PasteChat, PasteDriver
from .record import note
from .sites import Site, home
from .tools import ToolError


class Backend(BackendBridge):
    """Own the project's background tasks and one chat per browser tab."""

    def __init__(self) -> None:
        super().__init__()
        self.chat: Chat | None = None
        self.agent: Agent | None = None
        self.mcp: McpTools | None = None
        self.show_outlines = True
        self._ids = itertools.count(1)
        self._always: set[str] = set()
        self._pending: tuple[int, asyncio.Future] | None = None
        self._turn: asyncio.Task | None = None
        self._pick: asyncio.Task | None = None
        self._watch: asyncio.Task | None = None
        self._chats: dict[Driver, Chat] = {}  # one for each browser tab
        self._opening: tuple[asyncio.Task, Driver] | None = None
        self._mcp_task: asyncio.Task | None = None
        self._mcp_stop = asyncio.Event()
        self._closing = False
        self._requests: dict[
            asyncio.Task, bool
        ] = {}  # task -> already closing a driver
        self._lock = asyncio.Lock()
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._run, name="harness", daemon=True
        )
        self._thread.start()

    # Worker tasks

    async def _set_project(self, project: Path) -> None:
        async with self._lock:
            self.agent = None
            await self._stop_servers()
            hdl, version, server = await asyncio.to_thread(self._find_hcomp)
            await self._connect_servers(project, server)
            count = self.mcp.connected
            linked = ", hcomp linked" if hdl else ""
            self.servers.emit(
                f"MCP: {count} server{'' if count == 1 else 's'}{linked}"
            )
            note(
                "start",
                f"project opened, {count} MCP servers with "
                f"{len(self.mcp.tools)} tools, "
                f"{version or 'no hcomp'}",
            )
            self._always.clear()
            self.agent = Agent(self.chat, self.mcp, project, self, hdl)

    async def _connect_servers(self, project: Path, server: str) -> None:
        ready = self.loop.create_future()
        self._mcp_stop = asyncio.Event()
        self._mcp_task = asyncio.create_task(
            self._serve(project, self._mcp_stop, ready, server)
        )
        self.servers.emit("MCP: connecting")
        # A failed context manager can finish before signalling readiness.
        # Surface its error and release the lock so another project can
        # open.
        await asyncio.wait(
            (ready, self._mcp_task), return_when=asyncio.FIRST_COMPLETED
        )
        if self._mcp_task.done():
            await self._mcp_task
            raise ToolError("The MCP connection stopped during setup.")
        self.mcp = ready.result()

    def _find_hcomp(self) -> tuple[HdlSettings | None, str, str]:
        """The settings if there is a program to use, its version, and its path
        if it is also an
        MCP server."""
        settings = HdlSettings.load()
        if not settings.hcomp:
            return None, "", ""
        try:
            version = program_version(settings.hcomp)
        except ValueError as e:
            self.error(
                f"VHDL and Verilog are not checked: {e} See HDL tools in "
                f"Settings."
            )
            return None, "", ""
        return (
            settings,
            version,
            settings.hcomp if has_server(settings.hcomp) else "",
        )

    async def _serve(
        self,
        project: Path,
        stop: asyncio.Event,
        ready: asyncio.Future,
        hcomp: str,
    ) -> None:
        # MCP connections must be opened and closed by the same task.
        async with McpTools(home() / "mcp.json", project, self, hcomp) as mcp:
            ready.set_result(mcp)
            await stop.wait()

    async def _stop_servers(self) -> None:
        if self._mcp_task:
            self._mcp_stop.set()
            await asyncio.wait({self._mcp_task}, timeout=10)
            self._mcp_task = self.mcp = None

    async def _set_site(self, site: Site | None, driver: Driver | None) -> None:
        if self._opening:
            await self._cancel(
                self._opening[0]
            )  # it may be waiting for the user
        async with self._lock:
            await self._cancel(self._watch)
            self.chat = None
            if site is None or driver is None:
                return
            if driver not in self._chats:
                if site.open_in == "extension":
                    self.hint("Press Allow in your browser to connect")
                self._opening = (asyncio.current_task(), driver)
                try:
                    await driver.start()
                finally:
                    self._opening = None
                kind = PasteChat if isinstance(driver, PasteDriver) else Chat
                self._chats[driver] = kind(site, driver, self)
            self.chat = self._chats[driver]
            self.chat.site = site  # another tab may have learned more about it
            self.chat.note(f"now in use, open in {site.open_in}")
            await self._watch_chat()

    async def _forget(self, driver: Driver) -> None:
        if self._opening and self._opening[1] is driver:
            await self._cancel(self._opening[0])
        async with self._lock:
            if chat := self._chats.pop(driver, None):
                if chat is self.chat:
                    await self._cancel(self._watch)
                    self.chat = None
                await driver.close()

    async def _watch_chat(self) -> None:
        await self._cancel(self._watch)
        self._watch = asyncio.create_task(self._watching(self.chat))

    async def _update_site(self, site: Site) -> None:
        async with self._lock:
            if self.chat and self.chat.site.name == site.name:
                self.chat.site = site
                if isinstance(self.chat.driver, WindowDriver):
                    self.chat.driver.site = site

    async def _watching(self, chat: Chat) -> None:
        """Keep the "found" lights and outlines up to date."""
        while True:
            try:
                await self._survey(chat=chat)
                if not self._turn and (reply := await chat.later()):
                    self._submit(
                        self._start(
                            lambda reply=reply: self.agent.resume(reply)
                        )
                    )
            except PageBusy:
                pass
            except TabClosed:
                return
            except BrowserError as e:
                self._fail(str(e))
                self.surveyed.emit(chat.driver, {"closed": True})
                return
            await asyncio.sleep(1)

    async def _survey(
        self, redo: bool = False, chat: Chat | None = None
    ) -> None:
        chat = chat or self.chat
        if not chat or self._pick:
            return
        report = await chat.survey(redo)
        if report["changed"]:
            self.site_changed.emit(copy.deepcopy(chat.site))
        await chat.outline(self.show_outlines)
        self.surveyed.emit(chat.driver, report)

    async def _start(self, work) -> None:
        if self._turn:
            return
        self._turn = asyncio.current_task()
        self.working.emit(True)
        problem = ""
        try:
            await self._prepare_turn()
            await work()
        except asyncio.CancelledError:
            problem = "after Stop"
            self._fail("Stopped.", True)
        except BrowserError as e:
            problem = "after the problem"
            self._fail(str(e), True)
        except ToolError:
            problem = "after the problem"
            raise
        finally:
            self._turn = None
            note("turn", "over")
            if problem:
                self._submit(self._describe_page(problem))
            if self.agent and (changes := self.agent.files.take_changes()):
                self.changed.emit(changes)
            self.working.emit(False)

    async def _prepare_turn(self) -> None:
        # Finish any change of tab, site or project before the turn starts.
        async with self._lock:
            pass
        if not self.agent or not self.chat:
            raise BrowserError("The website is not ready yet.")
        self.agent.chat = self.chat

    async def _describe_page(self, why: str) -> None:
        """Put in the debug log how the page is built."""
        if not (chat := self.chat):
            return
        try:
            text = await asyncio.wait_for(chat.sketch(), 8)
        except (BrowserError, PageBusy, TimeoutError) as e:
            text = f"not possible: {type(e).__name__}"
        note("page", f"{chat.site.name}, {why}: {text}")

    async def _start_pick(self, part: str) -> None:
        if self._pick or not self.chat:
            return
        self._pick = asyncio.current_task()
        self.picking.emit(part)
        try:
            await self.chat.driver.show()
            if await self.chat.pick(part):
                self.chat.note(
                    f"the user picked {part}: {getattr(self.chat.site, part)}"
                )
                self.site_changed.emit(copy.deepcopy(self.chat.site))
        except asyncio.CancelledError:
            pass
        finally:
            self._pick = None
            self.picking.emit("")

    async def _cancel(self, task: asyncio.Task | None) -> None:
        if task and not task.done():
            task.cancel()
            await asyncio.wait({task}, timeout=5)

    async def _close(self) -> None:
        # Stop work waiting for a Qt page, for a person, or for setup holding
        # _lock. Do not interrupt a driver already being closed after a tab
        # went away.
        for task, cleanup in self._requests.items():
            if not cleanup:
                task.cancel()
        await self._cancel(self._watch)
        await asyncio.gather(*self._requests, return_exceptions=True)
        self.chat = None
        if self._mcp_task and self.mcp is None:
            self._mcp_task.cancel()  # setup never reached the stop event
        # No more tabs can open. Release separate browser profiles concurrently,
        # so one slow process cannot exhaust the shutdown timeout for all
        # others.
        drivers = list(self._chats)
        self._chats.clear()
        results = await asyncio.gather(
            *(driver.close() for driver in drivers),
            self._stop_servers(),
            return_exceptions=True,
        )
        for result in results:
            if isinstance(result, Exception):
                note(
                    "error",
                    f"Shutdown could not finish: {type(result).__name__}",
                )
