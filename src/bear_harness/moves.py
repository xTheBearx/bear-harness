"""Tell agents that one of them got another lead.

Such a note needs no answer, so it starts no turn and counts as no message in
a row. It waits for the next request or result that the agent gets anyway.
"""

from __future__ import annotations

from .mail_store import NOTE, Message
from .tools import ToolError

JOINED = """\
{name} reports to you from now on.{work} Give it work with send_message when \
you need it. Nothing has to be done for that now."""
LEFT = """\
{name} does not report to you any more. {now} leads it now. You give it no \
tasks and decide nothing for it from now on. If it still works on a task of \
yours, its answer comes to you."""
MOVED = """\
{now} from now on{before}. Finish what you are doing first. The answer to a \
task that you have goes to whoever gave it to you."""


class Moves:
    """Part of the post."""

    def notes_for(self, name: str) -> list[Message]:
        """What an agent is told with its next request."""
        return [
            m
            for m in self.mail.values()
            if m.kind == NOTE and m.state == "waits" and m.receiver == name
        ]

    def read(self, numbers: list[int]) -> None:
        for message in filter(None, map(self.mail.get, numbers)):
            if message.state == "waits":
                self.change(message, "read")

    def lead_changed(self, name: str, old: str, new: str, is_new: bool) -> None:
        """Only the user changes a lead, so the notes speak for the user."""
        member = self.member(name)
        if not member or old == new:
            return
        work = f" Its work: {member.task}." if member.task else ""
        self._note(new, name, True, JOINED.format(name=name, work=work))
        now = new or "The user"
        self._note(old, name, False, LEFT.format(name=name, now=now))
        if not is_new:  # a new one is told with its first request
            self._note_move(name, old, new)

    def _note_move(self, name: str, old: str, new: str) -> None:
        first = self._before(name, name)
        if first is not None:  # it does not know of the last move yet
            old = first
        if old == new:
            return
        now = f"You report to {new}" if new else "You report to me, the user,"
        before = f", and not to {old} any more" if old else ""
        text = MOVED.format(now=now, before=before)
        self._add_note(name, name, old, text)

    def _note(self, lead: str, name: str, joined: bool, text: str) -> None:
        """A lead that was not told of the last change yet is told of neither
        if they cancel each other."""
        if not lead:
            return
        if self._before(lead, name) is None:
            self._add_note(lead, name, not joined, text)

    def _before(self, receiver: str, name: str) -> object:
        """Take back a note about an agent that nobody has read. Returns what
        held before it, or None if there is no such note."""
        number, before = self._news.pop((receiver, name), (0, None))
        message = self.mail.get(number)
        if not message or message.state != "waits":
            return None
        self.change(message, "withdrawn", "It changed again before that")
        return before

    def _add_note(self, to: str, name: str, before: object, text: str) -> None:
        if message := self.note_to(to, text):
            self._news[to, name] = (message.id, before)

    def note_to(self, name: str, text: str) -> Message | None:
        """A note from Bear Harness, which starts no turn."""
        if not self.member(name):
            return None
        try:
            return self.add(Message("", name, text, NOTE))
        except ToolError as e:
            self.backend.fail(str(e))
            return None

    def forget_moves(self, name: str) -> None:
        """An agent is gone or has another name."""
        for receiver, about in list(self._news):
            if name in (receiver, about):
                self._before(receiver, about)
