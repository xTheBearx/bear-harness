"""Carry messages from agent to agent.

Sending never makes an agent wait. A message goes out at the end of the turn
that it was written in, and the receiver gets it once its own turn is over.
What it says at the end of the turn that follows goes back as the answer, which
starts a new turn of the sender.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from dataclasses import replace

from PySide6.QtCore import Signal

from .after_turn import TURN
from .driver import PageBusy
from .lead_post import LeadPost
from .mail_book import Member
from .mail_store import MOVING, NOTE, Message
from .rules import Rules
from .tools import ToolError
from .turn_ends import TurnEnds

LONGEST = 8000  # characters of one message
BEAT = 1  # seconds between looks at what has become due
HOUR = 3600


class Post(TurnEnds, LeadPost):
    due = Signal(object)  # the driver of an agent that has messages to get

    def __init__(self, backend) -> None:
        super().__init__(backend)
        self._in_a_row: dict[frozenset, int] = {}
        self._sent: dict[str, deque[float]] = {}  # when an agent's went out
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
            f"{message.name} goes to {member.name} when your turn is over, so "
            f"that all your work is saved by then.{later} The answer comes as "
            "a new message. Do not wait or ask for it. Finish your own work, "
            "then end your turn."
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
        else:
            message = self.timed(message)
        message = self.add(message)
        self.count_from_now(message)
        return message

    def count_from_now(self, message: Message) -> None:
        """An answer is late if none comes for a while from now."""
        if message.kind == "question":
            self._asked[message.id] = time.monotonic()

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
            if message.kind == "request":
                continue  # only the one who asks can ask again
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
                self.desk.undecided(message.id, "you took it back")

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
        self.new_turn(name)
        for pair in [p for p in self._in_a_row if name in p]:
            del self._in_a_row[pair]

    def _resume(self, name: str) -> None:
        """An agent that was stopped works again, so its messages can go."""
        if name not in self._stopped:
            return
        self._stopped.discard(name)
        for message in self.open_mail():
            if message.receiver == name and message.why == "stopped":
                timed = self.timed(message)
                self.change(message, timed.state, timed.why)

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
        self.sweep()
        self._tell_of_silence()
        self.desk.check()
        for member in list(self.members.values()):
            if self._is_free(member) and self._due(member.name):
                self.due.emit(member.driver)

    def _is_free(self, member: Member) -> bool:
        runner = self.runner_of(member)
        return bool(runner and not runner.turn)

    def _due(self, name: str, room: int = 0) -> list[Message]:
        """What an agent gets now: no more than fits in one request, and not
        too much from one sender within a minute."""
        mine = self._waiting_for(name)
        if requests := [m for m in mine if m.kind == "request"]:
            return requests[:1]  # somebody waits for it, and it comes alone
        found, sent = [], {}
        for m in mine:
            sent[m.sender] = sent.get(m.sender, self._just_sent(m.sender)) + 1
            if self._too_fast(m, sent[m.sender]):
                continue
            room -= len(m.text)
            if found and room < 0:
                break
            found.append(m)
        return found

    def _waiting_for(self, name: str) -> list[Message]:
        waiting = [m for m in self.mail.values() if m.state == "waits"]
        mine = [m for m in waiting if m.receiver == name]
        return [m for m in mine if m.why != TURN and m.kind != NOTE]

    def _too_fast(self, message: Message, count: int) -> bool:
        most = self.rules.a_minute
        return bool(most and message.sender and count > most)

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
            if messages[0].kind == "request":
                # It may be settled by now.
                if brief := self.desk.brief(messages[0]):
                    await runner.agent.consider(brief)
            else:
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
