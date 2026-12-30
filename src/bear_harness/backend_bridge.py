"""Pass window requests and approval decisions across the Qt thread boundary."""

from __future__ import annotations

import asyncio
import copy
import traceback
from collections.abc import Coroutine
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from .attach import Part
from .driver import (
    BrowserError,
    Driver,
    PageBusy,
)
from .record import first_sentence, note
from .sites import Site
from .tools import Change, ToolError


@dataclass
class Approval:
    id: int
    title: str
    detail: str
    can_always: bool
    change: tuple[Path, str, str] | None  # file, text before, text after


class BackendBridge(QObject):
    """Publish UI signals and submit work to the backend event loop."""

    said = Signal(str)  # text from the AI
    did = Signal(
        str, str, bool
    )  # what a tool did, its result, whether it worked
    failed = Signal(
        str, bool
    )  # a problem, and whether reading the reply again may help
    hinted = Signal(str)  # what the harness is waiting for
    asked = Signal(object)  # an Approval
    answered = Signal()  # the open approval is settled
    send_wanted = Signal(
        bool, str
    )  # the user must press send, or this button, on the page or not
    working = Signal(bool)
    surveyed = Signal(
        object, object
    )  # a Driver, and what is known of its page: Chat.survey
    picking = Signal(str)  # the part being picked, or ""
    copied = Signal(str)  # a message for the user to paste into the website
    copied_wanted = Signal(
        bool
    )  # the user must copy the reply, or no longer has to
    site_changed = Signal(object)  # a Site with newly found parts
    servers = Signal(str)
    listed = Signal(object)  # the project's files, for the @ suggestions
    changed = Signal(
        object
    )  # the turn is over and changed these files, a list of Change
    unsent = Signal(
        str, object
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
            remaining = asyncio.all_tasks(self.loop)
            for task in remaining:
                task.cancel()
            if remaining:
                self.loop.run_until_complete(asyncio.wait(remaining, timeout=1))
            self.loop.close()

    def _call(self, callback, *args) -> None:
        if not self._closing:
            self.loop.call_soon_threadsafe(callback, *args)

    def _submit(self, work: Coroutine, *, cleanup: bool = False) -> None:
        if self._closing:
            work.close()
            return
        asyncio.run_coroutine_threadsafe(self._report(work, cleanup), self.loop)

    async def _report(self, work: Coroutine, cleanup: bool) -> None:
        if self._closing:
            work.close()
            return
        task = asyncio.current_task()
        self._requests[task] = cleanup
        try:
            await work
        except (BrowserError, ToolError) as e:
            self._fail(str(e))
        except PageBusy:
            self._fail("The page is still loading. Try again in a moment.")
        except (
            Exception
        ) as e:  # nothing may fail silently in a background thread
            note(
                "error",
                "".join(traceback.format_tb(e.__traceback__))
                + type(e).__name__,
            )
            self._fail(f"Unexpected problem: {type(e).__name__}: {e}")
        finally:
            self._requests.pop(task)

    def _fail(self, text: str, can_read: bool = False) -> None:
        note("error", first_sentence(text), text)
        self.failed.emit(text, can_read)

    # Window requests

    def set_project(self, project: Path) -> None:
        self._submit(self._set_project(project))

    def reload_servers(self) -> None:
        if self.agent:
            self._submit(self._set_project(self.agent.project))

    def set_site(self, site: Site | None, driver: Driver | None) -> None:
        """Use the chat in one tab. The chats in other tabs stay as they are."""
        self._submit(self._set_site(copy.deepcopy(site), driver))

    def update_site(self, site: Site) -> None:
        """Use changed settings without reopening the page."""
        self._submit(self._update_site(copy.deepcopy(site)))

    def forget(self, driver: Driver) -> None:
        """A tab was closed."""
        self._submit(self._forget(driver), cleanup=True)

    def send(self, text: str, parts: list[Part] | None = None) -> None:
        sent = []

        async def work() -> None:
            try:
                await self.agent.turn(text, parts)
            finally:
                sent.append(self.agent.sent)

        async def whole() -> None:
            try:
                await self._start(work)
            finally:
                if not any(sent):
                    self.unsent.emit(text, parts or [])

        self._submit(whole())

    def list_files(self) -> None:
        async def work() -> None:
            if agent := self.agent:
                self.listed.emit(await asyncio.to_thread(agent.files.names))

        self._submit(work())

    def switched(self, changes: list[Change]) -> None:
        """Changes were undone or made again, which the AI is told with the next
        request."""

        def work() -> None:
            if self.chat:
                self.chat.switched += [
                    c for c in changes if c not in self.chat.switched
                ]

        self._call(work)

    def read_again(self) -> None:
        async def resume() -> None:
            self.chat.accept_current()
            await self.agent.resume()

        self._submit(self._start(resume))

    def new_window_tab(self) -> None:
        async def work() -> None:
            driver = self.chat.driver
            await driver.new_tab()
            self.chat = self._chats[driver] = type(self.chat)(
                self.chat.site, driver, self
            )
            self.agent.chat = self.chat
            await self._watch_chat()

        self._submit(self._start(work))

    def use_copied(self, text: str) -> None:
        self._call(lambda: self.chat.take(text))

    def stop(self) -> None:
        self._call(lambda: self._turn and self._turn.cancel())

    def answer(self, approval_id: int, refusal: str | None) -> None:
        self._call(self._settle, approval_id, refusal)

    def always_allow(self, approval: Approval) -> None:
        def work() -> None:
            if self._pending and self._pending[0] == approval.id:
                self._always.add(self._pending_key)
                self._settle(approval.id, None)

        self._call(work)

    def pick(self, part: str) -> None:
        self._submit(self._start_pick(part))

    def cancel_pick(self) -> None:
        self._call(lambda: self._pick and self._pick.cancel())

    def detect_again(self) -> None:
        self._submit(self._survey(redo=True))

    def describe_page(self) -> None:
        self._submit(self._describe_page("asked for by the user"))

    def set_outlines(self, on: bool) -> None:
        self.show_outlines = on

    def close(self) -> None:
        """Start shutdown. A page may itself be waiting for the Qt thread."""
        if self._closing:
            return
        self._closing = True
        self.blockSignals(True)
        self.loop.call_soon_threadsafe(self.loop.stop)

    def wait_closed(self, timeout: float = 25) -> bool:
        """After the GUI loop exits, allow pending browser and MCP cleanup to
        finish."""
        self._thread.join(timeout)
        return not self._thread.is_alive()

    # Callbacks from the agent and chat in the worker thread

    def say(self, text: str) -> None:
        self.said.emit(text)

    def activity(self, text: str, result: str, ok: bool = True) -> None:
        self.did.emit(text, result, ok)

    def error(self, text: str) -> None:
        self._fail(text)

    def hint(self, text: str) -> None:
        note("status", text)
        self.hinted.emit(text)

    def press_send(self, wanted: bool, name: str = "") -> None:
        self.send_wanted.emit(wanted, name)

    def copy(self, text: str) -> None:
        self.copied.emit(text)

    def want_copied(self, wanted: bool) -> None:
        self.copied_wanted.emit(wanted)

    def found(self) -> None:
        self.site_changed.emit(copy.deepcopy(self.chat.site))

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
            next(self._ids), title, detail, bool(always_key), change
        )
        future = self.loop.create_future()
        self._pending, self._pending_key = (approval.id, future), always_key
        self.asked.emit(approval)
        note("approval", "asked", f"{title}\n{detail}")
        try:
            refusal = await future
            note(
                "approval", "declined" if refusal else "allowed", refusal or ""
            )
            return refusal
        finally:
            self._pending = None
            self.answered.emit()

    def _settle(self, approval_id: int, refusal: str | None) -> None:
        # The id makes sure a late click never answers a newer question.
        if (
            self._pending
            and self._pending[0] == approval_id
            and not self._pending[1].done()
        ):
            self._pending[1].set_result(refusal)
