"""Messages wait until their sender has done its work.

An agent often asks for a review in the same breath as it writes the file, or
even before. So what it writes to others goes out at the end of its turn, when
every edit is decided and saved and every command is over.
"""

from __future__ import annotations

from dataclasses import replace

from .mail_store import HANDED, Message

# Why a message is where it is.
TURN = "turn"  # it waits for the end of the turn that it was written in
BROKE = "broke"  # that turn had a problem, and may still go on
CUT = "cut"  # that turn was stopped
EARLY = "Something it may depend on did not work"


class AfterTurn:
    """Part of the post."""

    def at_work(self, name: str) -> bool:
        member = self.member(name) if name else None
        runner = self.runner_of(member) if member else None
        return bool(runner and runner.turn)

    def timed(self, message: Message) -> Message:
        """A message on its way out, which waits for its sender's turn."""
        asks = message.kind in ("question", "answer", HANDED)
        why = TURN if asks and self.at_work(message.sender) else ""
        return replace(message, state="waits", why=why)

    def _written(self, name: str, *whys: str) -> list[Message]:
        return [
            m for m in self.open_mail() if m.sender == name and m.why in whys
        ]

    def let_out(self, name: str) -> None:
        """The turn of an agent is over, and its work is done."""
        for message in self._written(name, TURN, BROKE):
            self.count_from_now(message)
            self.change(message, "waits")

    def keep_back(self, name: str, why: str) -> None:
        """The turn ended before its work was done, so the user decides."""
        for message in self._written(name, TURN):
            self.change(message, "held", why)

    def sweep(self) -> None:
        """An agent was closed in the middle of its turn, so nothing else
        ends the wait."""
        for message in self.open_mail():
            if message.why == TURN and not self.at_work(message.sender):
                self.change(message, "held", CUT)

    def new_turn(self, name: str) -> None:
        """The user asks for something else, so an earlier problem is not
        mended by the end of this turn."""
        for message in self._written(name, BROKE):
            self.change(message, "held", CUT)

    def take_back(self, name: str) -> list[str]:
        """Something went wrong in this turn. Returns who gets no message."""
        early = self._written(name, TURN)
        for message in early:
            self.change(message, "withdrawn", EARLY)
            about = self.mail.get(message.about)
            # What it was about is open again.
            if message.kind in ("answer", HANDED) and about:
                self.change(about, "sent")
                self._handed.setdefault(name, []).append(about.id)
        return [f"{m.name} to {m.receiver}" for m in early]
