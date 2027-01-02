"""Pass window requests and approval decisions across the Qt thread boundary."""

from __future__ import annotations

import asyncio
import copy
import traceback
from collections.abc import Coroutine
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from .attach import Part
from .chat import Chat
from .driver import (
    BrowserError,
    Driver,
    PageBusy,
)
from .record import first_sentence, note
from .runner import Approval, Verdict
from .sites import Site
from .tools import Change, ToolError

LOADING = "The page is still loading. Try again in a moment."


class BackendBridge(QObject):
    """Publish UI signals and submit work to the backend event loop."""

    # Most signals end with the Driver of the chat they are about. None stands
    # for the chat in front.
    said = Signal(str, object)  # text from the AI
    did = Signal(
        str, str, bool, object
    )  # what a tool did, its result, whether it worked
    failed = Signal(
        str, bool, object
    )  # a problem, and whether reading the reply again may help
    missing = Signal(
        str, str, object
    )  # a part that was not found on the page, and what to tell the user
    hinted = Signal(str, object)  # what the harness is waiting for
    asked = Signal(object, object)  # an Approval
    answered = Signal(object)  # the open approval is settled
    send_wanted = Signal(
        bool, str, object
    )  # the user must press send, or this button, on the page or not
    working = Signal(bool, object)
    tested = Signal(
        str, bool, object
    )  # the reply to a test message, or what went wrong
    surveyed = Signal(
        object, object
    )  # a Driver, and what is known of its page: Chat.survey
    picking = Signal(str)  # the part being picked, or ""
    picked = Signal(str, object)  # a part the user showed, or "" after a cancel
    copied = Signal(
        str, object
    )  # a message for the user to paste into the website
    copied_wanted = Signal(
        bool, object
    )  # the user must copy the reply, or no longer has to
    site_changed = Signal(object)  # a Site with newly found parts
    spent = Signal()  # an API agent used up some money or tokens
    session_kept = Signal(object)  # an outside agent has a new chat of its own
    servers = Signal(str)
    listed = Signal(object)  # the project's files, for the @ suggestions
    changed = Signal(
        object, object
    )  # the turn is over and changed these files, a list of Change
    unsent = Signal(
        str, object, object
    )  # a request that did not reach the website, and its parts

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()
        # close() wakes this thread. Keep running here while drivers and servers
        # clean up, without tying up the Qt thread or pumping a nested event
        # loop.
        try:
            self.loop.run_until_complete(asyncio.wait_for(self._close(), 20))
        except Exception as e:
            note("error", f"Shutdown could not finish: {type(e).__name__}")
        finally:
            self.asks.close()
            remaining = asyncio.all_tasks(self.loop)
            for task in remaining:
                task.cancel()
            if remaining:
                self.loop.run_until_complete(asyncio.wait(remaining, timeout=1))
            self.loop.close()

    def _call(self, callback, *args) -> None:
        if not self._closing:
            self.loop.call_soon_threadsafe(callback, *args)

    def submit(
        self,
        work: Coroutine,
        *,
        cleanup: bool = False,
        driver: Driver | None = None,
    ) -> None:
        """Run work in the background. A problem is shown in the driver's
        chat."""
        if self._closing:
            work.close()
            return
        report = self._report(work, cleanup, driver)
        asyncio.run_coroutine_threadsafe(report, self.loop)

    async def _report(
        self, work: Coroutine, cleanup: bool, driver: Driver | None
    ) -> None:
        if self._closing:
            work.close()
            return
        task = asyncio.current_task()
        self._requests[task] = cleanup
        try:
            await work
        except (BrowserError, ToolError) as e:
            self.fail(str(e), driver=driver)
        except PageBusy:
            self.fail(LOADING, driver=driver)
        except (
            Exception
        ) as e:  # nothing may fail silently in a background thread
            note(
                "error",
                "".join(traceback.format_tb(e.__traceback__))
                + type(e).__name__,
            )
            self.fail(
                f"Unexpected problem: {type(e).__name__}: {e}", driver=driver
            )
        finally:
            self._requests.pop(task)

    def fail(
        self, text: str, can_read: bool = False, driver: Driver | None = None
    ) -> None:
        note("error", first_sentence(text), text)
        self.failed.emit(text, can_read, driver)

    # Window requests

    def set_project(self, project: Path) -> None:
        self.post.ask(self.post.set_project, project)
        self.submit(self._set_project(project))

    def reload_servers(self) -> None:
        if self.workspace:
            self.submit(self._set_project(self.workspace.project))

    def set_site(self, site: Site | None, driver: Driver | None) -> None:
        """Use the chat in one tab. The chats in other tabs stay as they are."""
        self.submit(self._set_site(copy.deepcopy(site), driver))

    def open_behind(self, site: Site, driver: Driver) -> None:
        self.submit(
            self._open_behind(copy.deepcopy(site), driver), driver=driver
        )

    def update_site(self, site: Site) -> None:
        """Use changed settings without reopening the page."""
        self._submits[site.name] = site.submit
        self.submit(self._update_site(copy.deepcopy(site)))

    def set_submit(self, name: str, submit: str) -> None:
        """Change who presses send on a website, also for chats at work."""
        self._submits[name] = submit
        self.submit(self._set_submit())

    def set_role(self, driver: Driver, role: str, reminder: str = "") -> None:
        """What the AI is told of itself with the next request. A reminder is
        for one whose earlier chat is gone."""

        def work() -> None:
            runner = self.runner(driver)
            runner.role, runner.reminder = role, reminder

        self._call(work)

    def test(self, driver: Driver) -> None:
        """Send a short message to see whether the reply can be read."""
        self.submit(self._test(driver), driver=driver)

    def forget(self, driver: Driver) -> None:
        """A tab was closed."""
        self.submit(self._forget(driver), cleanup=True)

    # These act on one chat, so they still reach it after a change of tab.

    def send(self, text: str, parts: list[Part], driver: Driver) -> None:
        sent = []

        async def whole() -> None:
            runner = self.runner(driver)

            async def work() -> None:
                self.post.user_wrote(driver, text)
                try:
                    await runner.agent.turn(text, parts)
                finally:
                    sent.append(runner.agent.sent)

            try:
                await runner.run(work)
            finally:
                if not any(sent):
                    self.unsent.emit(text, parts, driver)

        self.submit(whole(), driver=driver)

    def read_again(self, driver: Driver) -> None:
        async def work() -> None:
            runner = self.runner(driver)

            async def resume() -> None:
                runner.chat.accept_current()
                await runner.agent.resume()

            await runner.run(resume)

        self.submit(work(), driver=driver)

    def new_window_tab(self, driver: Driver) -> None:
        async def work() -> None:
            runner = self.runner(driver)

            async def replace() -> None:
                await driver.new_tab()
                old = runner.chat
                runner.chat = type(old)(old.site, driver, runner)
                runner.renew()
                if runner is self.current:
                    await self._watch_chat()

            await runner.run(replace)

        self.submit(work(), driver=driver)

    def switched(self, changes: list[Change], driver: Driver) -> None:
        """Changes were undone or made again. The next request tells the AI."""

        def work() -> None:
            runner = self._runners.get(driver)
            if runner and (chat := runner.chat):
                chat.switched += [c for c in changes if c not in chat.switched]
            self.post.keep_changes(driver, changes)

        self._call(work)

    def use_copied(self, text: str, driver: Driver) -> None:
        def work() -> None:
            if runner := self._runners.get(driver):
                runner.chat.take(text)

        self._call(work)

    def stop(self, driver: Driver | None = None) -> None:
        # As a task of its own it runs after the start of a turn that was asked
        # for just before, so Stop is never too early.
        async def work() -> None:
            runner = self._runners.get(driver) if driver else self.current
            if runner:
                runner.stop()

        self.submit(work())

    def answer(
        self, approval_id: int, refusal: str | None, always: bool = False
    ) -> None:
        def work() -> None:
            for runner in self._runners.values():
                runner.settle(approval_id, Verdict(refusal), always)

        self._call(work)

    def always_allow(self, approval: Approval) -> None:
        """Allow this and all like it, in the chat that asked."""
        self.answer(approval.id, None, always=True)

    def list_files(self) -> None:
        async def work() -> None:
            if workspace := self.workspace:
                self.listed.emit(await asyncio.to_thread(workspace.names))

        self.submit(work())

    def pick(self, part: str) -> None:
        self.submit(self._start_pick(part))

    def cancel_pick(self) -> None:
        self._call(lambda: self._pick and self._pick.cancel())

    def detect_again(self) -> None:
        self.submit(self._survey(redo=True))

    def describe_page(self) -> None:
        if runner := self.current:
            self.submit(runner.describe_page("asked for by the user"))

    def set_outlines(self, on: bool) -> None:
        self.show_outlines = on

    def close(self) -> None:
        """Start shutdown. A page may itself be waiting for the Qt thread."""
        if self._closing:
            return
        self._closing = True
        self.blockSignals(True)
        self.copies.close()
        self.loop.call_soon_threadsafe(self.loop.stop)

    def wait_closed(self, timeout: float = 25) -> bool:
        """After the GUI loop exits, allow pending browser and MCP cleanup to
        finish."""
        self._thread.join(timeout)
        return not self._thread.is_alive()

    def found(self, chat: Chat) -> None:
        """A chat learned where a part of its page is."""
        self.site_changed.emit(copy.deepcopy(chat.site))
