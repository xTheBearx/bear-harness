"""Survey the current browser frame and manage selector picking."""

from __future__ import annotations

import asyncio
from urllib.parse import urlsplit

from .driver import BrowserError, PageBusy
from .record import note

LABELS = {"input": "Message box", "send": "Send button", "reply": "Reply text"}


class ChatControls:
    """Selector discovery and interactive picking on a chat session."""

    @property
    def _selectors(self) -> dict:
        s = self.site
        return {
            k: getattr(s, k)
            for k in ("input", "send", "reply", "busy", "blocked")
        }

    async def _call(self, function: str, *args) -> object:
        return await self.driver.call(self.site.frame, function, *args)

    async def _on_site(self) -> bool:
        return urlsplit(await self.driver.url()).hostname in self.site.hosts

    async def _state(self) -> dict | None:
        """What the page shows, or None while loading or on another site."""
        try:
            state = (
                await self._call("state", self._selectors)
                if await self._on_site()
                else None
            )
        except PageBusy:
            state = None  # there is nothing to see yet
        self._note_state(state)
        return state

    # The debug log

    def note(self, text: str, private: str = "") -> None:
        note("chat", f"{self.site.name}: {text}", private)

    def _note_change(self, about: str, now: object, text: str) -> None:
        if self._noted.get(about) != now:
            self._noted[about] = now
            self.note(text)

    def _note_state(self, state: dict | None) -> None:
        if state is None:
            self._note_change(
                "page", None, "the page is loading or on another site"
            )
            return
        on = [
            k
            for k in ("input", "send", "sendable", "busy", "blocked", "empty")
            if state.get(k)
        ]
        signs = state.get("signs", [])
        self._note_change(
            "page",
            (state["count"], bool(state["text"]), on, signs),
            f"page has {', '.join(on) or 'nothing'}; {state['count']} "
            "replies, the last with "
            f"{len(state['text'])} characters"
            + (f"; signs of writing: {signs}" if signs else ""),
        )

    async def sketch(self) -> str:
        """How the page is built, without its text."""
        frames = [f for f in await self.driver.frames() if f != self.site.frame]
        text = await self._call("sketch", self._selectors, self._message)
        host = urlsplit(await self.driver.url()).hostname
        where = f"on {host}" + (
            f", in the frame {self.site.frame}" if self.site.frame else ""
        )
        return f"{where}{f', other frames: {frames}' if frames else ''}\n{text}"

    async def survey(self, redo: bool = False) -> dict:
        """Look for missing controls and report each one. Redo checks all."""
        host = urlsplit(await self.driver.url()).hostname or ""
        report = {
            "host": host,
            "on_site": host in self.site.hosts,
            "changed": False,
            "sign_in": False,  # whether the page asks for one
        }
        report |= {part: "missing" for part in LABELS}
        if not report["on_site"]:
            return report
        try:
            if redo or not (
                self.site.input and self.site.reply and self.site.send
            ):
                report["changed"] = await self._detect(redo)
            state = await self._call("state", self._selectors)
            self._record_controls(report, state)
            if report["input"] != "found":
                report["sign_in"] = await self._call("signIn")
        except PageBusy:
            return report | {"loading": True}
        return report

    def _record_controls(self, report: dict, state: dict) -> None:
        # A saved selector may point to the surrounding panel.
        if state["field"]:
            self.site.input, report["changed"] = state["field"], True
        for part in ("input", "send"):
            if getattr(self.site, part):
                report[part] = "found" if state[part] else "hidden"
        if self.site.reply:
            report["reply"] = "found" if state["count"] else "waiting"
        for part, name in LABELS.items():
            place = getattr(self.site, part)
            self._note_change(
                part,
                (report[part], place),
                f"{name} {report[part]}: {place or 'no place known'}",
            )

    async def _detect(self, redo: bool) -> bool:
        frames = (
            [self.site.frame]
            if self.site.input and not redo
            else ["", *await self.driver.frames()]
        )
        for frame in frames:
            try:
                found = await self.driver.call(frame, "detect")
            except (PageBusy, BrowserError):
                continue  # a frame that loads is asked at the next look
            if self._apply_selectors(frame, found, redo):
                return True
        return False

    def _apply_selectors(self, frame: str, found: dict, redo: bool) -> bool:
        if not found["input"] and not self.site.input:
            return False
        new = {
            p: s
            for p, s in found.items()
            if s and (redo or not getattr(self.site, p))
        }
        if not new:
            return False
        if "input" in new:
            self.site.frame = frame
        for part, selector in new.items():
            setattr(self.site, part, selector)
        return True

    async def outline(self, on: bool) -> None:
        marks = {LABELS[p]: getattr(self.site, p) for p in LABELS} if on else {}
        try:
            if await self._on_site():
                await self._call("marks", marks)
        except PageBusy:
            pass  # they are drawn again each second

    async def pick(self, part: str) -> bool:
        """Ask the user to click a page element. Return False on cancel."""
        frame, selector = await self._click(part)
        if selector == "cancelled":
            return False
        if part == "reply":
            self.ui.hint(
                "Now click your own latest message, so the two can be "
                "told apart"
            )
            frame, selector = await self._click("user")
            if selector == "cancelled":
                return False
        if not selector:
            raise BrowserError(
                "The AI's replies and your messages look the same to the "
                "harness here. Send one "
                "more message by hand and pick again, or enter a selector "
                "in Settings."
            )
        host = urlsplit(await self.driver.url()).hostname
        if host and host not in self.site.hosts:
            # The user just confirmed the chat is on this host.
            self.site.hosts.append(host)
        if part == "reply":
            await self._check_reply(frame, selector)
        self.site.frame = frame
        setattr(self.site, part, selector)
        return True

    async def _check_reply(self, frame: str, selector: str) -> None:
        chosen = self._selectors | {"reply": selector}
        for _ in range(20):
            try:
                state = await self.driver.call(frame, "state", chosen)
                break
            except PageBusy:
                await asyncio.sleep(0.15)
        else:
            raise BrowserError("The page is still loading. Pick again then.")
        if self._is_mine(state["text"]):
            raise BrowserError(
                "That place also holds your own message. Pick again: "
                "click inside the AI's "
                "reply first, then your own message in the chat (not its "
                "title)."
            )

    async def _click(self, kind: str) -> tuple[str, str]:
        frames: list[str] = []
        try:
            while True:
                selected = await self._poll_pick(kind, frames)
                if selected is not None:
                    return selected
                await asyncio.sleep(0.15)
        finally:
            for frame in frames:
                try:
                    await self.driver.call(frame, "pickStop")
                except (PageBusy, BrowserError):
                    pass  # the frame is gone, and its marks with it

    async def _poll_pick(self, kind: str, frames: list[str]):
        for frame in ["", *await self.driver.frames()]:
            try:
                if frame not in frames:
                    await self.driver.call(frame, "pickStart", kind)
                    frames.append(frame)
                result = await self.driver.call(frame, "pickResult")
            except PageBusy:
                if frame in frames:
                    frames.remove(frame)
                continue
            if result is not None:
                return frame, result
        return None
