"""Read, combine and recognize answers from a chat page."""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher

from . import pace
from .driver import BrowserError, PageBusy
from .protocol import OWN_TEXT, incomplete, parse, unread
from .sites import BUILTIN


def letters(text: str) -> str:
    return "".join(c for c in text if c.isalnum())


def same_answer(old: str, new: str) -> bool:
    """Whether a change only touched up an answer. For example, Duck.ai
    adds the AI name if the user continues with its answer.
    """
    calls = parse(old)
    if calls or parse(new):
        return calls == parse(new)
    lines = [
        [letters(line) for line in text.split("\n") if letters(line)]
        for text in (old, new)
    ]
    return SequenceMatcher(None, *lines, autojunk=False).ratio() > 0.5


@dataclass
class Reply:
    text: str
    blocks: list[str]
    other: bool = False  # A separate answer the user got on the page.
    panel: str = ""  # what the AI put next to the chat, in a canvas or the like


class ReplyReader:
    """Turn selectors, browser state and continuations into complete replies."""

    async def rest(self) -> None:
        """Remember the page at turn end so later() can spot new content."""
        self._late, self._rest_due = None, False
        try:
            self._resting = await self._call(
                "settle", self._selectors, self._message
            )
        except PageBusy:
            # later() asks again, or it would miss every answer.
            self._resting, self._rest_due = None, True

    async def later(self) -> Reply | None:
        """Return a new finished answer after the turn, if there is one."""
        if self._rest_due:
            await self.rest()
        if self._resting is None:
            return None
        state = await self._state()
        now = state and await self._call(
            "later", self._selectors, self._message
        )
        if self._unchanged_answer(state, now):
            self._late = None
        elif not self._late or self._late[0] != now:
            self._late = (now, self._now())
        elif self._now() - self._late[1] >= self._pause(state, now["text"]):
            if unread(now["text"]):
                now = await self._read()
            await self.rest()
            if not self._is_mine(now["text"]):
                return Reply(now["text"], now["blocks"], other=True)
        return None

    def _unchanged_answer(self, state, now) -> bool:
        return (
            not now
            or not now["text"].strip()
            or state["busy"]
            or same_answer(self._resting, now["text"])
        )

    async def _unsent(self) -> bool:
        """Whether the last message still awaits manual submission."""
        if self.site.submit != "manual" or not self._message:
            return False
        try:
            typed = await self._call("typed", self._selectors)
        except PageBusy:
            return False  # what was typed went with the page that held it
        return letters(typed) == letters(self._message)

    async def _touched_up(self, now: tuple[int, str]) -> bool:
        """Whether this is the old answer pending a manual send."""
        count, text = self._baseline
        return (
            now[0] == count
            and same_answer(text, now[1])
            and await self._unsent()
        )

    def _is_mine(self, text: str) -> bool:
        """Whether the reply text includes one of the user's messages."""
        found, last = letters(text), letters(self._message)
        starts = [s for s in self._sent if len(s) >= 80] + [
            letters(t) for t in OWN_TEXT
        ]
        return any(s in found for s in starts) or (
            len(last) >= 20 and found == last
        )

    def _check_stall(self, idle: float) -> None:
        if idle >= self.site.reply_timeout:
            raise BrowserError(
                "Generation timed out without progress. Check the browser tab."
            )

    def _pause(
        self, state: dict, text: str, *, saw_busy: bool = False
    ) -> float:
        """How long the answer must stay unchanged before it is read."""
        if state.get("more"):  # the page offers to continue, so it has stopped
            return self.site.stable_seconds
        # Writing indicators sometimes remain after generation ends.
        if state["writing"]:
            return self.site.stable_seconds * 20
        # A partial call suggests the AI is still writing. An echo of our
        # own message usually means it has yet to start.
        early = incomplete(text) or letters(text) == letters(self._message)
        stable = self.site.stable_seconds
        if early:
            return stable * 10
        # Without a stop button transition a quiet stream may resume.
        return stable if saw_busy else stable + min(2.0, stable)

    # Reading a reply

    async def _read(self) -> dict:
        """Scroll through virtual editors before reading the full reply."""
        for step in range(600):
            if not await self._call(
                "unroll", self._selectors, self._message, step == 0
            ):
                break
            await self._sleep(0.1)
        return await self._call("read", self._selectors, self._message)

    async def _continued(
        self, state: dict, heads: list[tuple[int, dict]]
    ) -> bool:
        """Request the rest of a cut-off answer. Return True if asked."""
        if len(heads) >= 20:
            return False
        heads.append((state["count"], await self._read()))
        # A bare "Continue" can also mean that the user agrees to something.
        clear = " " in state["more"] or incomplete(state["text"])
        if self.site.submit == "auto" and clear:
            await self._sleep(pace.reserve(self.site))
            if await self._call("pressMore", self._selectors, self.site.hosts):
                pace.sent(self.site)
                self.note(
                    f'the answer was cut off, so "{state["more"]}" was pressed'
                )
                return True
        self.note(
            "the answer was cut off, and the user is asked to press "
            f'"{state["more"]}"'
        )
        self._told = True
        self.ui.press_send(True, state["more"])
        await self.driver.show()
        return True

    def _joined(
        self, count: int, data: dict, heads: list[tuple[int, dict]]
    ) -> dict:
        """Join answers that the page split across separate replies."""
        for number, head in reversed(heads):
            if count == number or letters(data["text"]).startswith(
                letters(head["text"])[:200]
            ):
                continue  # it is in the same reply
            if incomplete(head["text"]):
                # Split calls may be invalid. Let the AI repeat the call.
                return head
            data = {
                "text": f"{head['text']}\n{data['text']}",
                "blocks": head["blocks"] + data["blocks"],
                "panel": data.get("panel") or head.get("panel", ""),
            }
        return data

    async def _find_place(self) -> bool:
        """Replace a reply selector that includes the user's messages."""
        known = [BUILTIN.get(self.site.name, {}).get("reply", "")]
        known.append((await self._call("detect"))["reply"])
        for place in known:
            if not place or place == self.site.reply:
                continue
            state = await self._call(
                "state", self._selectors | {"reply": place}
            )
            if state["count"] and not self._is_mine(state["text"]):
                self.note(
                    f"replies are in {place}, as {self.site.reply} holds the "
                    "user's message"
                )
                self.site.reply = place
                self.ui.found()
                # Don't take a reply to an earlier message for the answer.
                new = await self._call(
                    "answered", self._selectors, self._message
                )
                self._baseline = (
                    (state["count"], state["text"])
                    if new is False
                    else (-1, "")
                )
                return True
        return False

    async def _missed(self) -> Reply | None:
        """Look for tool calls missed by the current reply selector."""
        now = await self._call("learn", self._selectors, self._message)
        now["calls"] = [c for c in now.get("calls", []) if not self._is_mine(c)]
        if not now["calls"]:
            return None
        if self._is_mine(now["text"]):
            now |= {"selector": "", "text": ""}
        if now["selector"] and now["selector"] != self.site.reply:
            self.site.reply = now["selector"]
            self.ui.found()
        return self._take(now)

    def _take(self, now: dict) -> Reply:
        self.note(f"reply found by its {len(now['calls'])} tool calls")
        self._waiting = False
        return Reply(now["text"] or "\n".join(now["calls"]), now["calls"])
