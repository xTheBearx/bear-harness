"""Find chat controls, send messages and wait for replies."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

from .chat_answers import Reply as Reply
from .chat_answers import ReplyReader
from .chat_answers import letters as letters
from .chat_answers import same_answer as same_answer
from .chat_controls import LABELS as LABELS
from .chat_controls import ChatControls
from .chat_delivery import MessageDelivery
from .driver import BrowserError, Driver, PageBusy, PartMissing
from .sites import Site
from .tools import Change


@dataclass
class _ReplyProgress:
    """Polling state for one reply selector, including any continuations."""

    last: tuple[int, str]
    since: float
    looked: float
    again: bool
    beside: int | None = None
    started: bool = False
    saw_busy: bool = False
    heads: list[tuple[int, dict]] = field(default_factory=list)
    cut: tuple[int, str] | None = None


class Chat(ChatControls, MessageDelivery, ReplyReader):
    """Own page state and poll a conversation until a stable answer arrives."""

    def __init__(self, site: Site, driver: Driver, ui) -> None:
        self.site = site
        self.driver = driver
        self.ui = ui
        self._baseline: tuple[int, str] = (0, "")
        self._waiting = False  # a message was sent and its reply not yet read
        self._message = ""
        self._sent: list[str] = []  # Start of each message in this chat.
        self._resting: str | None = None  # Last reply once the turn ends.
        self._late: tuple[dict, float] | None = None  # Later reply and time.
        self._as_is = False  # Accept the current reply even if cut off.
        self._told = False  # Asked the user to request a continuation.
        self.introduced = False  # The AI has received its instructions.
        self.shown: dict[str, str] = {}  # Files last sent in full.
        self.switched: list[Change] = []  # Undo/redo since the last request.
        self._noted: dict[str, object] = {}  # Details already logged.

    @staticmethod
    def _now() -> float:
        return time.monotonic()

    @staticmethod
    async def _sleep(seconds: float) -> None:
        await asyncio.sleep(seconds)

    async def wait_reply(self) -> Reply:
        """Read the next stable reply or report why polling could not finish."""
        started, self._told = time.monotonic(), False
        try:
            reply = await self._wait_reply()
            reply.other = await self._unsent()
            self.note(
                f"reply of {len(reply.text)} characters "
                f"and {len(reply.blocks)} code blocks after "
                f"{time.monotonic() - started:.0f} s"
                + (", not to the message" * reply.other),
                "\n--- code block ---\n".join([reply.text, *reply.blocks]),
            )
            return reply
        finally:
            self._as_is = False
            self.ui.press_send(False)

    async def _learn_reply(self) -> Reply | None:
        """Find replies by watching what follows the last message.

        Return the reply if only the tool calls identify it.
        """

        last, since = None, time.monotonic()
        saw_busy = False
        while not self.site.reply:  # the regular survey may recognise it first
            await asyncio.sleep(0.3)
            state = await self._state()
            idle = time.monotonic() - since
            now = await self._learn_sample(state, idle)
            if now is None:
                continue
            if now["sent"]:
                self.ui.press_send(False)
            saw_busy |= state["busy"]
            if now != last:
                last, since = now, time.monotonic()
                continue
            if state["busy"]:
                self._check_stall(idle)
                continue
            if reply := self._consider_place(now, state, idle, saw_busy):
                return reply
        return None

    async def _learn_sample(self, state, idle):
        if state is None:
            if idle > 20:
                raise BrowserError("The browser is no longer on the chat page.")
            return None
        try:
            return await self._call("learn", self._selectors, self._message)
        except PageBusy:
            return None

    def _consider_place(self, now, state, idle, saw_busy):
        # A repeated copy of our message is not a reply.
        if self._is_mine(now["text"]):
            now = now | {"selector": "", "text": ""}
        wait = self._pause(state, now["text"], saw_busy=saw_busy)
        if now["selector"] and idle >= wait:
            self.site.reply = now["selector"]
            self.ui.found()
        elif now.get("calls") and idle >= wait:
            return self._take(now)
        elif self._place_timeout(now, idle, wait):
            raise PartMissing(
                "reply",
                "The reply could not be found on the page. Pick it there, and "
                "Bear Harness reads it.",
            )

        return None

    def _place_timeout(self, now, idle, wait):
        return (now["text"] and idle >= wait * 3) or (
            idle > self.site.reply_timeout
            and (now["sent"] or self.site.submit == "auto")
        )

    async def _wait_reply(self, again: bool = False) -> Reply:
        if not self.site.reply:
            if reply := await self._learn_reply():
                return reply
            if again:
                self._baseline = (-1, "")
        start = time.monotonic()
        progress = _ReplyProgress(self._baseline, start, start, again)
        while True:
            await asyncio.sleep(0.3)
            idle = time.monotonic() - progress.since
            state = await self._state()
            if state is None:
                if idle > 20:
                    raise BrowserError(
                        "The browser is no longer on the chat page."
                    )
                continue
            if state["blocked"]:
                raise BrowserError(
                    "The website is asking for you: a check, an error or a "
                    "usage limit. Sort it out on the browser tab."
                )
            if await self._in_progress(state, progress, idle):
                continue
            if reply := await self._quiet_reply(state, progress, idle):
                return reply

    async def _in_progress(
        self, state: dict, progress: _ReplyProgress, idle: float
    ) -> bool:
        """Update the timer when the reply text or a side panel changes."""
        now = (state["count"], state["text"])
        if (
            not progress.started
            and now != self._baseline
            and await self._touched_up(now)
        ):
            self._baseline = progress.last = now
        beside = state.get("beside", 0)
        changed = now != progress.last or beside != progress.beside
        busy = state["busy"]
        progress.saw_busy |= busy
        if not (changed or busy):
            return False
        self._started(progress, now, busy)
        if changed:
            progress.last, progress.beside = now, beside
            progress.since = time.monotonic()
        else:
            self._check_stall(idle)
        return True

    def _started(self, progress, now, busy) -> None:
        if not progress.started and (now != self._baseline or busy):
            progress.started = True
            self.ui.press_send(False)
        if self._told and (now != progress.last or busy):
            self._told = False
            self.ui.press_send(False)

    async def _quiet_reply(
        self, state: dict, progress: _ReplyProgress, idle: float
    ) -> Reply | None:
        """Return a stable reply or wait for more evidence on the page."""
        now = progress.last
        if now == progress.cut and (self._told or idle < 20):
            return None  # still waiting for the rest
        if self._has_text(now):
            if idle >= self._pause(state, now[1], saw_busy=progress.saw_busy):
                return await self._read_ready(state, progress)
        elif self._empty(state, progress, idle):
            return await self._empty_reply()
        elif self._look_again(progress, idle):
            try:
                if reply := await self._look_elsewhere(state, progress):
                    return reply
            except PageBusy:
                return None
        self._check_timeout(progress, idle)
        return None

    def _has_text(self, now) -> bool:
        return now != self._baseline and bool(now[1].strip())

    def _empty(self, state, progress, idle) -> bool:
        return (
            progress.last != self._baseline
            and state["empty"]
            and idle >= self._pause(state, "", saw_busy=progress.saw_busy) * 3
        )

    def _look_again(self, progress, idle) -> bool:
        return (
            idle > self.site.stable_seconds
            and time.monotonic() - progress.looked > 3
        )

    async def _look_elsewhere(self, state, progress):
        # A tool call elsewhere can reveal the actual reply selector.
        progress.looked = time.monotonic()
        if missed := await self._missed():
            return missed
        if (
            not progress.again
            and not state["count"]
            and await self._find_place()
        ):
            return await self._wait_reply(again=True)
        return None

    def _check_timeout(self, progress, idle) -> None:
        if idle > self.site.reply_timeout and (
            progress.started or self.site.submit == "auto"
        ):
            text = "No reply arrived. Check the page."
            if progress.last[0]:
                raise BrowserError(text)
            raise PartMissing("reply", f"{text} If there is one, pick it.")

    async def _empty_reply(self) -> Reply | None:
        """A buttons-only answer may put its content in a separate panel."""
        try:
            data = await self._read()
        except PageBusy:
            return None
        if missed := await self._missed():
            return missed
        self._waiting = False
        return Reply(**data)

    async def _read_ready(
        self, state: dict, progress: _ReplyProgress
    ) -> Reply | None:
        """Collect a stable answer, requesting a continuation when offered."""
        now = progress.last
        try:
            if state["writing"]:
                await self._call("ignoreSigns")
            if self._can_continue(state, progress):
                if await self._continued(state, progress.heads):
                    progress.cut, progress.since = now, time.monotonic()
                    return None
            data = self._joined(now[0], await self._read(), progress.heads)
        except PageBusy:
            return None
        if self._is_mine(data["text"]):
            return await self._retry_selector(progress.again)
        if "@@tool" not in data["text"]:
            if "@@tool" in data.get("panel", ""):
                data["blocks"] = [data.pop("panel")]
            elif missed := await self._missed():
                return missed
        self._waiting = False
        return Reply(**data)

    def _can_continue(self, state, progress) -> bool:
        return bool(
            state.get("more")
            and not self._as_is
            and progress.last != progress.cut
        )

    async def _retry_selector(self, again: bool) -> Reply | None:
        """Try one different selector if the current one includes our text."""
        try:
            found = not again and await self._find_place()
        except PageBusy:
            return None
        if again or not (found or self._message):
            raise PartMissing(
                "reply",
                "The place set for replies holds your own message. Pick the "
                "reply on the page, and Bear Harness reads it.",
            )
        if not found:
            self.note("the place for replies holds the user's message")
            self.site.reply = ""  # Learn the selector as on a new website.
        return await self._wait_reply(again=True)

    def take_back(self) -> None:
        """A message did not go out. On a website nothing is left of it."""

    def accept_current(self) -> None:
        """Make the next wait_reply() take whatever reply is on the page now."""
        self._as_is = True
        self._baseline = (-1, "")
