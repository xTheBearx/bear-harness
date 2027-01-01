"""Carry messages from agent to agent.

Sending never makes an agent wait. The receiver gets a message once its own
turn is over, and what it says at the end of the turn that follows goes back
as the answer, which starts a new turn of the sender.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from dataclasses import replace

from PySide6.QtCore import Signal

from .agent_request import shorten
from .driver import PageBusy
from .mail_book import MailBook, Member
from .mail_store import MOVING, Message
from .rules import Rules
from .tools import ToolError

LONGEST = 8000  # characters of one message
BEAT = 1  # seconds between looks at what has become due
HOUR = 3600


class Post(MailBook):
    due = Signal(object)  # the driver of an agent that has messages to get

    def __init__(self, backend) -> None:
        super().__init__(backend)
        self._in_a_row: dict[frozenset, int] = {}
        self._sent: dict[str, deque[float]] = {}  # when an agent's went out
        self._handed: dict[str, list[int]] = {}  # receiver -> not ended yet
        self._stopped: set[str] = set()  # agents that the user stopped
        self._asked: dict[int, float] = {}  # question -> when it was let out
        self._cleaned = time.monotonic()

    # --- what agents ask -----------------------------------------------------

    def send(self, sender: str, to: str, text: str) -> str:
        """Returns what to tell the sender. Raises ToolError."""
        member = self.member(to)
        if not member or member.name == sender:
            names = ", ".join(m.name for m in self.others(sender)) or "none"
            raise ToolError(f"There is no agent named {to}. Others: {names}.")
        message = self._put(Message(sender, member.name, self._body(text)))
        if message.why == "row":
            return (
                f"{message.name} is held back: you and {member.name} wrote "
                f"{self.rules.in_a_row} messages without the user, who is "
                "asked now. End your turn."
            )
        if message.state == "held":
            return (
                f"{message.name} is held back, as the user stopped "
                f"{member.name}. Go on without the answer, or end your turn."
            )
        later = "" if member.driver else " It is not open, so it may take long."
        return (
            f"{message.name} goes to {member.name}.{later} The answer comes "
            "as a new message after your turn. Do not ask for it again. Go on "
            "with other work, or end your turn now."
        )

    def answer(self, sender: str, number: str, text: str) -> str:
        digits = number.strip().lower().removeprefix("m")
        about = self.mail.get(int(digits) if digits.isdecimal() else 0)
        mine = about and about.receiver == sender and about.kind == "question"
        if not mine:
            raise ToolError(f"You have no message {number} to answer.")
        if about.state in ("answered", "withdrawn"):
            raise ToolError(f"{about.name} is {about.state} already.")
        self._answer(about, self._body(text))
        return f"Your answer goes to {about.sender}."

    @staticmethod
    def _body(text: str) -> str:
        if not text.strip():
            raise ToolError("The message has no text.")
        if len(text) > LONGEST:
            raise ToolError(
                f"The message has {len(text)} characters. Use at most "
                f"{LONGEST}, and name files instead of copying them."
            )
        return text.strip()

    def _answer(self, about: Message, text: str) -> None:
        # The answer first: if it cannot be saved, the question stays open.
        self._put(
            Message(about.receiver, about.sender, text, "answer", about.id)
        )
        handed = self._handed.get(about.receiver, [])
        if about.id in handed:
            handed.remove(about.id)
        self.change(about, "answered")

    def _put(self, message: Message) -> Message:
        """Save a message and let it wait, unless something holds it back."""
        if message.kind != "notice" and self._too_many(message):
            message = replace(message, state="held", why="row")
        elif message.receiver in self._stopped:
            message = replace(message, state="held", why="stopped")
        elif not self.member(message.receiver):
            gone = f"{message.receiver} is not there any more"
            message = replace(message, state="failed", why=gone)
        message = self.add(message)
        if message.kind == "question":
            self._asked[message.id] = time.monotonic()
        return message

    def _too_many(self, message: Message) -> bool:
        pair, most = self._pair(message), self.rules.in_a_row
        self._in_a_row[pair] = self._in_a_row.get(pair, 0) + 1
        return bool(most) and self._in_a_row[pair] > most

    @staticmethod
    def _pair(message: Message) -> frozenset:
        return frozenset((message.sender, message.receiver))

    # --- what the user decides -----------------------------------------------

    def let_go(self, numbers: list[int]) -> None:
        """Let messages out that were held back or went wrong."""
        for message in filter(None, map(self.mail.get, numbers)):
            if message.state not in ("held", "failed", "unknown", "withdrawn"):
                continue
            self._in_a_row.pop(self._pair(message), None)
            self._stopped.discard(message.receiver)
            if self.member(message.receiver):
                self._asked[message.id] = time.monotonic()
                self.change(message, "waits")
            else:
                self._gone(message)
        self.beat()

    def withdraw(self, numbers: list[int]) -> None:
        for message in filter(None, map(self.mail.get, numbers)):
            if message.state in ("waits", "held", "failed", "unknown"):
                self.change(message, "withdrawn")

    def set_rules(self, rules: Rules) -> None:
        super().set_rules(rules)
        self.beat()

    def rename(self, old: str, new: str) -> None:
        for known in (self._handed, self._sent):
            if old in known:
                known[new] = known.pop(old)
        self._in_a_row = {
            frozenset(new if name == old else name for name in pair): count
            for pair, count in self._in_a_row.items()
        }
        super().rename(old, new)

    def user_wrote(self, driver, text: str) -> None:
        """The user is there, so the messages in a row start again."""
        self.keep(driver, "you", text)
        name = self.name_of(driver)
        self._handed.pop(name, None)
        self._resume(name)
        for pair in [p for p in self._in_a_row if name in p]:
            del self._in_a_row[pair]

    def _resume(self, name: str) -> None:
        """An agent that was stopped works again, so its messages can go."""
        if name not in self._stopped:
            return
        self._stopped.discard(name)
        for message in self.open_mail():
            if message.receiver == name and message.why == "stopped":
                self.change(message, "waits")

    # --- handing over --------------------------------------------------------

    async def run(self) -> None:
        """Look for what is due until the program ends."""
        told = ""
        while True:
            try:
                self._safely(self.beat)
            except Exception as e:  # or no message would ever go out again
                problem = f"Messages cannot go out: {type(e).__name__}: {e}"
                if problem != told:
                    told = problem
                    self.backend.fail(problem)
            await asyncio.sleep(BEAT)

    def beat(self) -> None:
        if not (self.store and self.backend.workspace):
            return
        if time.monotonic() - self._cleaned > HOUR:
            self._cleaned = time.monotonic()
            self.store.forget_old()
        self._tell_of_silence()
        for member in list(self.members.values()):
            if self._is_free(member) and self._due(member.name):
                self.due.emit(member.driver)

    def _is_free(self, member: Member) -> bool:
        runner = self.backend._runners.get(member.driver)
        return bool(runner and runner.chat and not runner.turn)

    def _due(self, name: str, room: int = 0) -> list[Message]:
        """What an agent gets now: no more than fits in one request, and not
        too much from one sender within a minute."""
        found, sent = [], {}
        for m in self.mail.values():
            if m.state != "waits" or m.receiver != name:
                continue
            sent[m.sender] = sent.get(m.sender, self._just_sent(m.sender)) + 1
            most = self.rules.a_minute
            if most and m.sender and sent[m.sender] > most:
                continue
            room -= len(m.text)
            if found and room < 0:
                break
            found.append(m)
        return found

    def _just_sent(self, sender: str) -> int:
        now = time.monotonic()
        return sum(now - t < 60 for t in self._sent.get(sender, ()))

    def deliver(self, driver) -> None:
        self.backend.submit(self._hand_over(driver), driver=driver)

    async def _hand_over(self, driver) -> None:
        """Give an agent what waits for it, as a turn of its own."""
        runner, name = self.backend.runner(driver), self.name_of(driver)

        async def work() -> None:
            site = runner.chat.site
            messages = self._due(name, site.max_chars // 2)
            if not messages:
                return
            self._handed[name] = [m.id for m in messages]
            for m in messages:
                times = self._sent.setdefault(m.sender, deque(maxlen=1000))
                times.append(time.monotonic())
                self.change(m, "going")
            await self._look_at(runner)
            await runner.agent.receive(messages)

        await runner.run(work)

    async def _look_at(self, runner) -> None:
        """Find the parts of a page that was never long in front. The one in
        front is looked at all the time."""
        chat = runner.chat
        for _ in range(10):
            known = chat.site.input or chat.site.open_in in ("copy", "api")
            if known or runner is self.backend.current:
                return
            try:
                await self.backend._survey(chat=chat)
            except PageBusy:
                pass
            await asyncio.sleep(0.5)

    def moved(self, driver, state: str) -> None:
        """What was handed to an agent is on its page now, or sent."""
        for number in self._handed.get(self.name_of(driver), []):
            message = self.mail.get(number)
            if not message or message.state not in MOVING:
                continue
            # Later parts of the same turn never take it back to the page.
            if MOVING.index(state) > MOVING.index(message.state):
                self.change(message, state)

    # --- how a turn ends -----------------------------------------------------

    def finished(self, driver, text: str) -> None:
        """A turn ended well. What the AI said last is its answer."""
        name = self.name_of(driver)
        self._resume(name)
        for message in map(self.mail.get, self._handed.pop(name, [])):
            if not message or message.state in ("answered", "withdrawn"):
                continue
            if message.kind == "question":
                answer = shorten(text, LONGEST) if text else "(no answer)"
                self._answer(message, answer)
            else:
                self.change(message, "read")
        self.backend.loop.call_soon(self._safely, self.beat)

    def broke(self, driver, why: str, stopped: bool) -> None:
        """A turn ended with a problem. The user may still go on with it."""
        name = self.name_of(driver)
        if self.backend._closing or not name:
            return
        handed = filter(None, map(self.mail.get, self._handed.get(name, [])))
        for message in [m for m in handed if m.open]:
            self.change(message, "failed", "You stopped it" if stopped else why)
            if message.kind == "question" and not stopped:
                self._tell(message, f"{name} could not answer: {why}")
        if stopped:
            self._stopped.add(name)
            self._hold(name)

    def _hold(self, name: str) -> None:
        for message in self.open_mail():
            if message.receiver == name and message.state == "waits":
                self.change(message, "held", "stopped")

    def leave(self, driver) -> None:
        """A chat starts again, so nothing of it can be answered any more."""
        self._handed.pop(self.name_of(driver), None)

    def _tell_of_silence(self) -> None:
        """Tell senders that no answer came for a while, once each."""
        if not (minutes := self.rules.patience):
            return
        late = time.monotonic() - 60 * minutes
        for m in self.open_mail():
            if m.state != "held" and self._asked.get(m.id, late) < late:
                self._tell(m, f"No answer from {m.receiver} for {minutes} min.")

    def _tell(self, about: Message, text: str) -> None:
        self._asked.pop(about.id, None)
        text += (
            " An answer can still come. Go on without it or ask another agent."
        )
        self._put(Message("", about.sender, text, "notice", about.id))
