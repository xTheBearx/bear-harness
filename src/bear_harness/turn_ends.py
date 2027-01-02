"""What the end of a turn means for the messages that it was about."""

from __future__ import annotations

import time

from .after_turn import BROKE, CUT, TURN, AfterTurn
from .agent_request import shorten
from .mail_store import NOTE, Message

LONGEST = 8000  # characters of one message
USER = "You"  # who stopped an agent, if it was no other agent


class TurnEnds(AfterTurn):
    """Part of the post: answers, failures and silence."""

    def finished(self, driver, text: str) -> None:
        """A turn ended well. What the AI said last is its answer."""
        name = self.name_of(driver)
        self._resume(name)
        for message in map(self.mail.get, self._handed.pop(name, [])):
            if not message or message.state in ("answered", "withdrawn"):
                continue
            if message.kind == "request":
                self.change(message, "read")
                self.desk.undecided(message.id, "it ended its turn")
            elif self.source(message):
                answer = shorten(text, LONGEST) if text else "(no answer)"
                self._answer(name, message, answer)
            else:
                self.change(message, "read")
        self.let_out(name)
        self.tasks.turn_over(name)
        self.rooms.turn_over(name)
        self.backend.loop.call_soon(self._safely, self.beat)

    def waits_for_answer(self, name: str) -> bool:
        return any(
            m.sender == name and m.kind == "question" and m.open
            for m in self.mail.values()
        )

    def is_expected(self, name: str) -> bool:
        """Whether an agent has another turn to come by itself."""
        return self.waits_for_answer(name) or any(
            m.receiver == name and m.kind != NOTE and m.state == "waits"
            for m in self.mail.values()
        )

    def broke(self, driver, why: str, stopped: str = "") -> None:
        """A turn ended with a problem. The user may still go on with it.
        ``stopped`` says who stopped it, if anyone did."""
        name = self.name_of(driver)
        if self.backend._closing or not name:
            return
        why = f"{stopped} stopped it" if stopped else why
        self._fail_handed(name, why, stopped)
        self.keep_back(name, CUT if stopped else BROKE)
        self.tasks.let_go(name)
        self.rooms.let_go(name)
        if stopped == USER:
            self._stopped.add(name)
            self._hold(name)

    def _fail_handed(self, name: str, why: str, stopped: str) -> None:
        handed = filter(None, map(self.mail.get, self._handed.get(name, [])))
        for message in [m for m in handed if m.open]:
            self.change(message, "failed", why)
            self.desk.undecided(message.id, why)
            self.settle_source(message, "failed", why)
            if self.asker(message) and not stopped:
                about = self.source(message)
                self._tell(about, f"{name} could not answer: {why}")

    def _hold(self, name: str) -> None:
        for message in self.open_mail():
            waits = message.state == "waits" and message.kind != NOTE
            if message.receiver == name and waits:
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
            if m.state == "held" or m.why == TURN:
                continue
            if self._asked.get(m.id, late) < late:
                self._tell(m, f"No answer from {m.receiver} for {minutes} min.")

    def _tell(self, about: Message, text: str) -> None:
        self._asked.pop(about.id, None)
        text += (
            " An answer can still come. Go on without it or ask another agent."
        )
        self._put(Message("", about.sender, text, "notice", about.id))
