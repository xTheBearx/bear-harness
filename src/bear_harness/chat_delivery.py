"""Send messages and validate exactly what the browser accepted."""

from __future__ import annotations

import asyncio
import time

from . import pace
from .chat_answers import letters
from .driver import BrowserError, PageBusy, PartMissing


def _message_text(text: str) -> str:
    """Use browser line endings and preserve spaces and blank lines."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _check_message(text: str, typed: str) -> None:
    if _message_text(typed) != _message_text(text):
        if not typed.strip():
            raise PartMissing(
                "input",
                "No text arrived in the message box, so nothing was sent. "
                "Pick the message box on the page, and it goes out.",
            )
        if typed.split() == text.split():
            raise BrowserError(
                "The site changed spacing or line breaks. Check the "
                "message before sending "
                "or use Copy and paste."
            )
        raise BrowserError(
            "The site did not accept the whole message "
            f"({len(typed)} of {len(text)} "
            "characters). Lower the longest message in Settings."
        )


ONLY_ANSWER = (
    "Nothing was done. Only answer the question for now: I ask several agents "
    "and then go on with one answer."
)


class MessageDelivery:
    """Prepare the input and send only after checking the field contents."""

    own_tools = False  # whether the agent edits and runs things by itself
    only_answer = False  # whether this turn may change nothing
    summaries = 0  # how often its program said that it shortened the chat

    async def get_ready(self, files) -> None:
        """Before a request to an agent with these files is written."""

    async def ready(self) -> dict:
        """Wait for the message box while the user signs in."""
        started, told = time.monotonic(), False
        while True:
            state = await self._state()
            if state and state["input"]:
                return state
            if not told and time.monotonic() - started > 4:
                told = True
                self.ui.hint(
                    "Waiting for the message box. Sign in on the browser tab "
                    "if needed"
                )
            await asyncio.sleep(0.4)

    async def send(self, text: str) -> None:
        """Check the field contents before requesting submission."""
        self._resting, self._rest_due = None, False
        state = await self.ready()
        if self._waiting:
            # Let the interrupted reply settle before watching for another.
            state = await self._settle(state)
        if self.site.submit == "auto":
            await asyncio.sleep(pace.reserve(self.site))
        self._baseline = (state["count"], state["text"])
        self.note(
            f"typing {len(text)} characters in {text.count(chr(10)) + 1} lines",
            text,
        )
        try:
            typed = await self._fill(text)
        except PageBusy:
            raise BrowserError(
                "The page changed while the message was typed. Try again."
            ) from None
        _check_message(text, typed)
        if self.site.submit == "manual":
            self.ui.press_send(True)
            await self.driver.show()
        else:
            await self._press_send(_message_text(text))
        self._waiting, self._message = True, text
        self._sent.append(letters(text)[:200])
        pace.sent(self.site)

    async def _fill(self, text: str) -> str:
        """Put the text in the message box. Returns what the box then holds."""
        page, hosts = self._selectors, self.site.hosts
        expected, ways = _message_text(text), []
        while True:
            how = await self._method(page, hosts, ways)
            if how == "paste":
                # Give an editor time to notice its selection.
                await asyncio.sleep(0.3)
            if not await self._call("fill", page, text, hosts, how):
                raise PageBusy
            await asyncio.sleep(0.2)
            typed = await self._call("typed", page)
            good = _message_text(typed) == expected
            self.note(
                f"entered by {how}: the box holds {len(typed)} characters, "
                + ("as it should" if good else "different from the original"),
                "" if good else typed,
            )
            if good or len(ways) == 2:
                return typed

    async def _method(self, page, hosts, ways) -> str:
        how = await self._call("select", page, hosts)
        if not how:
            raise PageBusy
        if how in ways:  # it did not work, so try another way
            how = "paste" if how == "type" else "type"
        ways.append(how)
        return how

    async def _press_send(self, expected: str) -> None:
        # Many sites enable the send button only after typing.
        for attempt in range(50):
            try:
                if not await self._send_ready(attempt):
                    await asyncio.sleep(0.2)
                    continue
                result = await self._call(
                    "send", self._selectors, self.site.hosts, expected
                )
                if result == "changed":
                    raise BrowserError(
                        "The message changed before sending. Check the browser "
                        "tab."
                    )
                if result:
                    self.note(
                        f"pressed {self.site.send or 'Enter'} "
                        f"at try {attempt + 1}"
                    )
                    return
            except PageBusy:
                pass  # pressed again only if the box still holds the message
            await asyncio.sleep(0.2)
        raise PartMissing(
            "send",
            "The send button was not found or could not be pressed, so nothing "
            "was sent. Pick it on the page, and your message goes out.",
        )

    async def _send_ready(self, attempt: int) -> bool:
        if (not self.site.send and attempt < 10) or attempt == 15:
            await self._find_send()
            return bool(self.site.send)
        return True

    async def _find_send(self) -> None:
        found = (await self._call("detect"))["send"]
        if found and found != self.site.send:
            self.site.send = found
            self.ui.found()

    async def _settle(self, state: dict) -> dict:
        since = time.monotonic()
        while (
            state["busy"] or time.monotonic() - since < self.site.stable_seconds
        ):
            await asyncio.sleep(0.3)
            now = await self._state() or state
            if (now["count"], now["text"]) != (state["count"], state["text"]):
                since = time.monotonic()
            elif now["busy"]:
                self._check_stall(time.monotonic() - since)
            elif state["busy"]:
                since = time.monotonic()
            state = now
        return state
