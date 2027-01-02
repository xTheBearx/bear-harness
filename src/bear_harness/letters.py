"""What agents and the user write, and who gets the answer.

A message can go to several agents. A hand-over passes on the work of an agent,
and with it the question that the agent was working on. A question of the user
to several agents changes nothing: they only answer.
"""

from __future__ import annotations

from dataclasses import replace

from .mail_store import (
    ASK,
    BY_USER,
    FROM_USER,
    HANDED,
    NOTE,
    TIMED,
    Message,
)
from .tools import ToolError
from .turn_ends import LONGEST

LONGEST_NOTE = 1000  # characters of a note to a room
CHOSEN = "chosen"  # why an answer stands out: the user went on with it


class Letters:
    """Part of the post."""

    # --- what agents ask -----------------------------------------------------

    def send(self, sender: str, to: str, text: str) -> str:
        """Returns what to tell the sender. Raises ToolError."""
        people, text = self._addressees(sender, to), self._body(text)
        sent: list[Message] = []
        for member in people:
            about = sent[0].id if sent else 0
            sent.append(
                self._put(Message(sender, member.name, text, about=about))
            )
        return "\n".join([*map(self._told, sent), self._what_next(sent)])

    def _addressees(self, sender: str, to: str) -> list:
        names = [n for n in to.replace(";", ",").split(",") if n.strip()]
        found = {}
        for name in names or [to]:
            member = self.member(name)
            if not member or member.name == sender:
                others = ", ".join(m.name for m in self.others(sender))
                raise ToolError(
                    f"There is no agent named {name.strip()}. Others: "
                    f"{others or 'none'}."
                )
            found[member.name] = member
        return list(found.values())

    def _told(self, message: Message) -> str:
        """What became of a message that was just written."""
        name, to = message.name, message.receiver
        if message.why == "row":
            return (
                f"{name} is held back: you and {to} wrote "
                f"{self.rules.in_a_row} messages without the user, who is "
                "asked now."
            )
        if message.state == "held":
            return f"{name} is held back, as the user stopped {to}."
        later = (
            ""
            if self.member(to).driver
            else " It is not open, so it may take long."
        )
        return (
            f"{name} goes to {to} when your turn is over, so that all your "
            f"work is saved by then.{later}"
        )

    @staticmethod
    def _what_next(sent: list[Message]) -> str:
        if all(m.state == "held" for m in sent):
            return "Go on without the answer, or end your turn."
        comes = (
            "The answers come together in a new message, once all are there."
            if len(sent) > 1
            else "The answer comes as a new message."
        )
        return (
            f"{comes} Do not wait or ask for it. Finish your own work, then "
            "end your turn."
        )

    def answer(self, sender: str, number: str, text: str) -> str:
        digits = number.strip().lower().removeprefix("m")
        about = self.mail.get(int(digits) if digits.isdecimal() else 0)
        mine = about and about.receiver == sender and self.source(about)
        if not mine:
            raise ToolError(f"You have no message {number} to answer.")
        if about.state in ("answered", "withdrawn"):
            raise ToolError(f"{about.name} is {about.state} already.")
        if self._passed_on(about):
            raise ToolError(f"You handed {about.name} over already.")
        self._answer(sender, about, self._body(text))
        return f"Your answer goes to {self.asker(about) or 'the user'}."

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

    # --- who gets the answer -------------------------------------------------

    def source(self, message: Message) -> Message | None:
        """The question that is answered by working on this message, which is
        another one if the work was handed over. None if nobody asked."""
        if message.kind in ("question", ASK):
            return message
        if message.kind == HANDED:
            return self.mail.get(message.about)
        return None

    def asker(self, message: Message) -> str:
        """Who gets the answer. Empty for the user, or if there is none."""
        source = self.source(message)
        return source.sender if source else ""

    def _answer(self, name: str, about: Message, text: str) -> None:
        # The answer first: if it cannot be saved, the question stays open.
        source = self.source(about)
        self._put(Message(name, source.sender, text, "answer", source.id))
        handed = self._handed.get(name, [])
        if about.id in handed:
            handed.remove(about.id)
        self.change(about, "answered")
        if source.id != about.id:
            self.change(source, "answered")

    def group(self, message: Message) -> list[Message]:
        """All messages that were written to several agents at once."""
        first = message.about or message.id
        return [
            m
            for m in self.mail.values()
            if m.kind == message.kind
            and first in (m.id, m.about)
            and m.sender == message.sender
        ]

    def _waits_for_rest(self, answer: Message) -> bool:
        """Whether an answer waits for those of others that were asked too.
        One that is held back, or that is late, is not waited for."""
        asked = self.mail.get(answer.about)
        if answer.kind != "answer" or not asked or asked.kind != "question":
            return False
        return any(
            m.open and m.state != "held" and m.id in self._asked
            for m in self.group(asked)
        )

    # --- handing work over ---------------------------------------------------

    def hand_over(self, sender: str, to: str, text: str) -> str:
        """An agent passes its work on. Whoever asked for it gets the answer
        from the next agent. Raises ToolError."""
        people = self._addressees(sender, to)
        if len(people) > 1:
            raise ToolError("Hand your work over to one agent only.")
        name, work = people[0].name, self._in_hand(sender)
        source = self.source(work) if work else None
        if source and source.sender == name:
            raise ToolError(f"{name} asked you for this. Answer it instead.")
        text = self._body(text) + self.brief(sender, LONGEST - len(text) - 2)
        about = source.id if source else 0
        message = self._put(Message(sender, name, text, HANDED, about))
        if work:
            self._handed[sender].remove(work.id)
            if work is not source:
                self.change(work, "read")
        self.tasks.move(sender, name)
        if message.state == "held":
            return f"{self._told(message)} End your turn."
        gets = f" {name} answers {source.sender}." if source else ""
        return (
            f"Your work goes to {name} when your turn is over.{gets} Say in a "
            "sentence that you handed it over, and end your turn."
        )

    def _in_hand(self, name: str) -> Message | None:
        """The one message that an agent works on, if somebody waits for what
        comes of it. With several it is not clear which one is meant."""
        mine = [self.mail.get(n) for n in self._handed.get(name, [])]
        asked = [m for m in mine if m and m.kind != ASK and self.source(m)]
        return asked[0] if len(asked) == 1 else None

    def _passed_on(self, message: Message) -> bool:
        source = self.source(message)
        return any(
            m.kind == HANDED
            and m.about == source.id
            and m.sender == message.receiver
            and m.open
            for m in self.mail.values()
        )

    def settle_source(self, message: Message, state: str, why: str) -> None:
        """Work that was handed over ends without an answer."""
        source = self.source(message) if message.kind == HANDED else None
        if source and source.state != "answered":
            self.change(source, state, why)

    # --- notes to a room ------------------------------------------------------

    def room_of(self, name: str) -> list[str]:
        """The lead of an agent, the agents beside it and those under it."""
        lead = self.tree.above(name)[:1]
        beside = self.tree.led_by(lead[0]) if lead else []
        found = dict.fromkeys([*lead, *beside, *self.tree.led_by(name)])
        return [n for n in found if n != name]

    def tell_room(self, sender: str, text: str) -> str:
        """Let the others around an agent know something. It starts no turn
        of theirs. Raises ToolError."""
        people, most = self.room_of(sender), self.rules.a_minute
        if not people:
            raise ToolError("You have no lead and lead nobody, so no room.")
        text = self._body(text)
        if len(text) > LONGEST_NOTE:
            raise ToolError(f"Use at most {LONGEST_NOTE} characters for that.")
        if most and self._just_sent(sender) >= most:
            raise ToolError("You wrote too much in this minute. Go on alone.")
        self.count_sent(sender)
        self.send_note(sender, people, text)
        return f"{', '.join(people)} will read it with the next message."

    def send_note(self, sender: str, people: list[str], text: str) -> None:
        first = 0
        for name in filter(self.member, people):
            note = self.add(Message(sender, name, text, NOTE, first))
            first = first or note.id

    # --- what the user writes ------------------------------------------------

    def write_to(self, names: list[str], text: str, ask: bool = False) -> None:
        """Write to agents for the user. With ``ask`` they only answer, and
        the answers belong together."""
        kind, first = ASK if ask else FROM_USER, 0
        for name in filter(self.member, names):
            self._user_is_there(name)
            message = self._put(Message("", name, text, kind, first))
            first = first or message.id
        self.beat()

    def write_scheduled(self, schedule: int, name: str, text: str) -> None:
        """Write to an agent at a time that the user set. The user may be
        away, so this ends no pause and lets nothing out that is held."""
        if self.member(name):
            self._put(Message("", name, text, TIMED, schedule))
            self.beat()

    def choose(self, number: int) -> None:
        """Go on with one of several answers to a question of the user."""
        answer = self.mail.get(number)
        asked = self.mail.get(answer.about) if answer else None
        if not asked or asked.kind != ASK:
            return
        others = [m for m in self.group(asked) if m.id != asked.id]
        self.change(answer, answer.state, CHOSEN)
        text = (
            "I asked you and other agents the same question, and I go on with "
            f"your answer to {asked.name}. Carry it out now."
            if others
            else f"I go on with your answer to {asked.name}. Carry it out now."
        )
        self.write_to([answer.sender], text)
        for other in others:
            self._add_note(
                other.receiver,
                answer.sender,
                "",
                f"About {other.name}: I go on with the answer of "
                f"{answer.sender}. Nothing has to be done for that.",
            )

    def _user_is_there(self, name: str) -> None:
        """The user writes to an agent, so it may work and talk again."""
        self._resume(name)
        for pair in [p for p in self._in_a_row if name in p]:
            del self._in_a_row[pair]

    def _sorted_in(self, message: Message) -> Message:
        """The state of a new message, by who gets it."""
        if not message.receiver:  # the user, who reads it in the window
            return replace(message, state="read")
        free = message.kind in ("notice", *BY_USER)
        if not free and self._too_many(message):
            return replace(message, state="held", why="row")
        if message.receiver in self._stopped:
            return replace(message, state="held", why="stopped")
        if not self.member(message.receiver):
            gone = f"{message.receiver} is not there any more"
            return replace(message, state="failed", why=gone)
        return self.timed(message)
