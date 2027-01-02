"""Watches the clock for the schedules of the open project.

A schedule only writes a request to an agent, as the user would. It waits like
any other request, and each edit and command in it needs the same approval.
"""

from __future__ import annotations

import time
from dataclasses import replace

from PySide6.QtCore import QObject, QTimer, Signal

from .mail_store import TIMED, Message
from .schedule_store import Schedule, load_schedules, save_schedules
from .schedule_times import moment

GRACE = 120  # seconds that a request may be late and still count as on time
LOOK = 30  # seconds between looks, as a computer can sleep or change its clock
FAILURES = 3  # in a row, and a schedule is paused
JUST = 10  # seconds that a message takes at most to be written down


class ScheduleDesk(QObject):
    """``host`` is the main window: it knows the agents and the messages."""

    due = Signal(object)  # a schedule whose request is to go out now
    changed = Signal()
    told = Signal(str)  # something the user should know

    def __init__(self, host, clock=time.time) -> None:
        super().__init__()
        self.host, self.clock = host, clock
        self.project = ""
        self.day: tuple = ()
        self.all, self.problem = load_schedules()
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.look)

    def here(self) -> list[Schedule]:
        """Those of the open project."""
        return [one for one in self.all if one.project == self.project]

    def get(self, number: int) -> Schedule | None:
        return next((one for one in self.here() if one.id == number), None)

    def open(self, project: str) -> None:
        self.project = project
        self.changed.emit()
        # The agents of the project come first.
        self.timer.start(1000)

    def stop(self) -> None:
        self.timer.stop()

    # --- the clock -----------------------------------------------------------

    def look(self) -> None:
        """Send what is due, and look again when the next one is."""
        now, before = self.clock(), [replace(one) for one in self.all]
        for one in self.here():
            if one.on and one.next is not None and one.next <= now:
                self._reached(one, now)
        if before != self.all:
            self._keep()
        elif (day := time.localtime(now)[:3]) != self.day:
            self.day = day
            self.changed.emit()  # tomorrow is today now
        self._wait()

    def _wait(self) -> None:
        times = [one.next for one in self.here() if one.on and one.next]
        if times:
            left = min(times) - self.clock()
            self.timer.start(int(1000 * min(max(left, 0.05), LOOK)))
        else:
            self.timer.stop()

    def _reached(self, one: Schedule, now: float) -> None:
        planned = one.next
        one.next = one.timing.next_after(now, planned)
        if one.next is None:
            one.on = False
        when = moment(planned, now)
        if now - planned > GRACE and not one.catch_up:
            one.note = f"Missed {when}"
            one.why = (
                f"It was due {when}. Bear Harness or this project was not "
                "open then, or the computer slept."
            )
        elif why := self.hindrance(one):
            one.note, one.why = f"Skipped {when}", why
        else:
            self._send(one, now)

    # --- sending -------------------------------------------------------------

    def hindrance(self, one: Schedule) -> str:
        """Why its request cannot go out now."""
        if one.agent not in self.host.scheduled_names():
            return f"There is no agent named {one.agent} any more."
        last = self.latest(one)
        just = 0 <= self.clock() - one.sent < JUST
        if (last and last.open) or (just and not last):
            return f"{one.agent} is not done with the request before."
        return ""

    def _send(self, one: Schedule, now: float) -> None:
        one.sent, one.note, one.why = now, "", ""
        self.due.emit(one)

    def send_now(self, number: int) -> None:
        one = self.get(number)
        if one and not self.hindrance(one):
            self._send(one, self.clock())
            self._keep()

    def messages(self, one: Schedule) -> list[Message]:
        """What it sent, the oldest first."""
        mail = self.host.mail.values()
        return [m for m in mail if m.kind == TIMED and m.about == one.id]

    def latest(self, one: Schedule) -> Message | None:
        """The message of the last time it went out, once that is there."""
        sent = self.messages(one)
        # The clock of a message can be a moment ahead of ``sent``.
        last = sent[-1] if sent else None
        return last if last and last.at > one.sent - 1 else None

    def heard(self, message: Message) -> None:
        """Something happened with a message. One that fails again and again
        is not sent for ever."""
        if message.kind != TIMED or not (one := self.get(message.about)):
            return
        last = self.messages(one)[-FAILURES:]
        if (
            one.on
            and len(last) == FAILURES
            and all(m.state == "failed" for m in last)
        ):
            one.on = False
            one.note = "Paused"
            one.why = f"It failed {FAILURES} times in a row: {last[-1].why}"
            self.told.emit(
                f"The schedule for {one.agent} is paused, as it failed "
                f"{FAILURES} times in a row."
            )
            self._keep()
            self._wait()
        self.changed.emit()

    # --- what the user does --------------------------------------------------

    def put(self, one: Schedule) -> None:
        """Add a schedule, or save a changed one. Raises OSError."""
        one.next = one.timing.next_after(self.clock())
        one.on, one.note, one.why = one.next is not None, "", ""
        old = list(self.all)
        others = [other for other in self.all if other.id != one.id]
        self.all = [*others, one]
        try:
            save_schedules(self.all)
        except OSError:
            self.all = old
            raise
        self.changed.emit()
        self._wait()

    def new_id(self) -> int:
        """Never that of an older one, whose messages may still be there."""
        taken = max((one.id for one in self.all), default=0)
        return max(int(self.clock()), taken + 1)

    def switch(self, number: int, on: bool) -> None:
        """Pause a schedule, or let it go on from now."""
        if not (one := self.get(number)):
            return
        one.on, one.note, one.why = on, "", ""
        one.next = one.timing.next_after(self.clock())
        if one.next is None:
            one.on = False
        self._keep()
        self._wait()

    def remove(self, number: int) -> None:
        self.all = [one for one in self.all if one.id != number]
        self._keep()
        self._wait()

    def rename(self, old: str, new: str) -> None:
        """An agent has a new name, in all projects."""
        mine = [one for one in self.all if one.agent == old]
        for one in mine:
            one.agent = new
        if mine and old != new:
            self._keep()

    def forget(self, name: str) -> None:
        """An agent was removed. Its schedules stay, for another agent."""
        mine = [one for one in self.all if one.agent == name]
        for one in mine:
            one.on, one.note = False, "Paused"
            one.why = f"{name} was removed. Change this to another agent."
        if mine:
            self._keep()
            self._wait()

    def _keep(self) -> None:
        try:
            save_schedules(self.all)
        except OSError as e:
            self.told.emit(f"The schedules could not be saved: {e}")
        self.changed.emit()
