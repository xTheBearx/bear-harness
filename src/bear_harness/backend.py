"""The background thread: runs the chats, MCP servers and the browser logic.

The window calls the public methods; answers come back as Qt signals.
"""

from __future__ import annotations

import asyncio
import copy
import itertools
import threading
from pathlib import Path

from .api_chat import ApiChat, ApiDriver
from .ask_server import AskServer
from .backend_bridge import BackendBridge
from .chat import Chat
from .copy_desk import CopyDesk
from .driver import (
    BrowserError,
    Driver,
    PageBusy,
    TabClosed,
    WindowDriver,
)
from .hdl import HdlSettings, has_server, program_version
from .mcp_client import McpTools
from .outside_chat import OutsideChat, OutsideDriver
from .paste import PasteChat, PasteDriver
from .post import Post
from .record import note
from .runner import Approval as Approval
from .runner import Runner, Workspace
from .sites import Site, home
from .tools import ToolError

CHATS = {
    ApiDriver: ApiChat,
    OutsideDriver: OutsideChat,
    PasteDriver: PasteChat,
}


class Backend(BackendBridge):
    """Own the project's background tasks and one chat per browser tab."""

    def __init__(self) -> None:
        super().__init__()
        self.current: Runner | None = None  # the chat in front
        self.workspace: Workspace | None = None
        self.mcp: McpTools | None = None
        self.show_outlines = True
        self._ids = itertools.count(1)
        self._pick: asyncio.Task | None = None
        self._watch: asyncio.Task | None = None
        self._runners: dict[Driver | None, Runner] = {}  # one for each tab
        self._submits: dict[str, str] = {}  # site name -> who presses send
        self._opening: tuple[asyncio.Task, Driver] | None = None
        self._mcp_task: asyncio.Task | None = None
        self._mcp_stop = asyncio.Event()
        self._closing = False
        self._requests: dict[
            asyncio.Task, bool
        ] = {}  # task -> already closing a driver
        self.changing = asyncio.Lock()  # of tab, site or project
        self.loop = asyncio.new_event_loop()
        self.post = Post(self)
        self.copies = CopyDesk(self)
        self.asks = AskServer(self.loop)  # for programs that ask here
        self.loop.call_soon(self._start_post)
        self._thread = threading.Thread(
            target=self._run, name="harness", daemon=True
        )
        self._thread.start()

    def _start_post(self) -> None:
        self.post.start()
        self._carrying = self.loop.create_task(self.post.run())

    @property
    def chat(self) -> Chat | None:
        return self.current.chat if self.current else None

    def next_id(self) -> int:
        return next(self._ids)

    def runner(self, driver: Driver | None) -> Runner:
        """The one for a tab. None stands for what belongs to no tab."""
        if driver not in self._runners:
            self._runners[driver] = Runner(self, driver)
        return self._runners[driver]

    # Worker tasks

    async def _set_project(self, project: Path) -> None:
        async with self.changing:
            self.workspace = None
            for runner in self._runners.values():
                runner.renew()
            await self._stop_servers()
            await self.copies.open(project)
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
            self.workspace = Workspace(project, self.mcp, hdl)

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
            self.fail(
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
        ui = self.runner(None)
        async with McpTools(home() / "mcp.json", project, ui, hcomp) as mcp:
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
        async with self.changing:
            await self._cancel(self._watch)
            self.current = None
            if site is None or driver is None:
                return
            runner = self.runner(driver)
            if not runner.chat:
                await self._open_chat(runner, site)
            self.current = runner
            if not runner.turn:
                # Another tab may have learned more about the site.
                runner.chat.site = site
            runner.chat.note(f"now in use, open in {site.open_in}")
            await self._watch_chat()

    async def _open_behind(self, site: Site, driver: Driver) -> None:
        """Open a chat that is not in front, for an agent that a lead wants."""
        async with self.changing:
            runner = self.runner(driver)
            if not runner.chat:
                await self._open_chat(runner, site)

    async def _open_chat(self, runner: Runner, site: Site) -> None:
        driver = runner.driver
        if site.open_in == "extension":
            runner.hint("Press Allow in your browser to connect")
        self._opening = (asyncio.current_task(), driver)
        try:
            await driver.start()
        finally:
            self._opening = None
        runner.chat = CHATS.get(type(driver), Chat)(site, driver, runner)

    async def _forget(self, driver: Driver) -> None:
        if self._opening and self._opening[1] is driver:
            await self._cancel(self._opening[0])
        async with self.changing:
            runner = self._runners.pop(driver, None)
            if runner and runner.chat:
                if runner is self.current:
                    await self._cancel(self._watch)
                    self.current = None
                await driver.close()

    async def _watch_chat(self) -> None:
        await self._cancel(self._watch)
        self._watch = asyncio.create_task(self._watching(self.current))

    async def _update_site(self, site: Site) -> None:
        async with self.changing:
            for chat in filter(None, (r.chat for r in self._runners.values())):
                if chat.site.name != site.name:
                    continue
                chat.site = copy.deepcopy(site)
                if isinstance(chat.driver, WindowDriver):
                    chat.driver.site = chat.site

    async def _set_submit(self) -> None:
        self._apply_submits()
        # Once more, for a tab that is being opened with the old setting.
        async with self.changing:
            self._apply_submits()

    def _apply_submits(self) -> None:
        for chat in filter(None, (r.chat for r in self._runners.values())):
            submit = self._submits.get(chat.site.name)
            chat.site.submit = submit or chat.site.submit

    async def _test(self, driver: Driver) -> None:
        runner = self.runner(driver)
        await runner.run(runner.test, needs_project=False)

    async def _watching(self, runner: Runner) -> None:
        """Keep the "found" lights and outlines up to date."""
        chat = runner.chat
        while True:
            try:
                await self._survey(chat=chat)
                if not runner.turn and (reply := await chat.later()):
                    self.submit(
                        runner.run(
                            lambda reply=reply: runner.agent.resume(reply)
                        ),
                        driver=runner.driver,
                    )
            except PageBusy:
                pass  # it is loading, and is looked at again in a second
            except TabClosed:
                return  # there is no page left to watch
            except BrowserError as e:
                self.fail(str(e), driver=runner.driver)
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

    async def _start_pick(self, part: str) -> None:
        if self._pick or not self.chat:
            return
        self._pick, chat = asyncio.current_task(), self.chat
        self.picking.emit(part)
        done = False
        try:
            await chat.driver.show()
            if done := await chat.pick(part):
                chat.note(f"the user picked {part}: {getattr(chat.site, part)}")
                self.site_changed.emit(copy.deepcopy(chat.site))
        except asyncio.CancelledError:
            pass
        finally:
            self._pick = None
            self.picking.emit("")
            self.picked.emit(part if done else "", chat.driver)

    async def _cancel(self, task: asyncio.Task | None) -> None:
        if task and not task.done():
            task.cancel()
            await asyncio.wait({task}, timeout=5)

    async def _close(self) -> None:
        # Stop work waiting for a Qt page, for a person, or for setup holding
        # the lock. Do not interrupt a driver already being closed after a tab
        # went away.
        for task, cleanup in self._requests.items():
            if not cleanup:
                task.cancel()
        await self._cancel(self._watch)
        await self._cancel(self._carrying)
        await asyncio.gather(*self._requests, return_exceptions=True)
        self.current = None
        if self._mcp_task and self.mcp is None:
            self._mcp_task.cancel()  # setup never reached the stop event
        # No more tabs can open. Release separate browser profiles concurrently,
        # so one slow process cannot exhaust the shutdown timeout for all
        # others.
        drivers = [r.driver for r in self._runners.values() if r.chat]
        self._runners.clear()
        self.post.stop()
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
