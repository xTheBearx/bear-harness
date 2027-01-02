"""Requests that go out at times the user set."""

from __future__ import annotations

import time

from PySide6.QtCore import Qt

from .api_prices import is_free
from .schedule_desk import ScheduleDesk
from .schedule_store import Schedule
from .schedule_times import EVERY, Timing
from .schedule_window import ScheduleWindow
from .schedules_view import Line
from .send_switch import send_note
from .sites import SiteError
from .spending import spending


class SchedulesMixin:
    """A schedule writes like the user and has no right of its own."""

    def _start_schedules(self) -> None:
        self.schedules = desk = ScheduleDesk(self)
        if desk.problem:
            self._start_problems.append(desk.problem)
        desk.due.connect(self._send_scheduled)
        desk.changed.connect(self._show_schedules)
        desk.told.connect(lambda text: self._say(text, "warn"))
        pane = self.agents.schedules
        pane.wanted.connect(self.new_schedule)
        pane.opened.connect(self.change_schedule)
        pane.switched.connect(desk.switch)
        pane.sent.connect(desk.send_now)
        pane.removed.connect(desk.remove)

    def scheduled_names(self) -> list[str]:
        """The agents that are still there after a restart."""
        return [agent.name for agent in self.team]

    def show_schedules(self) -> None:
        self.show_agents()
        self.agents.sections.setCurrentIndex(4)

    def _show_schedules(self) -> None:
        if self._closing:
            return
        desk, now = self.schedules, time.time()
        self.agents.schedules.show_lines(
            [
                Line(one, desk.latest(one), desk.hindrance(one), now)
                for one in desk.here()
            ]
        )

    # --- changing them --------------------------------------------------------

    def new_schedule(self, name: str = "") -> None:
        if not self.project:
            self._say("Open a project folder first.", "warn")
            return
        if not self.team:
            self._say("There is no saved agent yet. Add one first.", "warn")
            return
        chosen = self._chat.agent if self._chat else None
        name = name or (chosen.name if chosen in self.team else "")
        one = Schedule(
            self.schedules.new_id(),
            str(self.project),
            name or self.team[0].name,
            "",
            Timing(EVERY, minutes=60),
        )
        self._open_schedule(one, True)

    def change_schedule(self, number: int) -> None:
        if one := self.schedules.get(number):
            self._open_schedule(one, False)

    def _open_schedule(self, one: Schedule, new: bool) -> None:
        window = ScheduleWindow(self, one, new)
        window.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        window.accepted.connect(self.show_schedules)
        window.open()

    def about_sending(self, name: str) -> str:
        """What to know before something is sent to an agent unwatched."""
        agent = next((a for a in self.team if a.name == name), None)
        try:
            site = agent.open_site() if agent else None
        except SiteError as e:
            return f"{name} cannot be opened: {e}"
        if not agent:
            return ""
        if agent.api:
            if is_free(agent.api) or spending().limit:
                return ""
            return (
                f"{name} costs money, and no limit is set, so it can spend "
                "while you are away. Rules… in the Agents view has a limit "
                "for each day."
            )
        if agent.outside:
            return (
                f"{site.name} can use up your plan or cost money while you "
                "are away. Bear Harness has no limit for that."
            )
        return f"{site.name}: {send_note(site)}"

    # --- sending --------------------------------------------------------------

    def _send_scheduled(self, one: Schedule) -> None:
        """Open the agent if it is not, and write to it."""
        self._wake(one.agent)
        post = self.backend.post
        post.ask(post.write_scheduled, one.id, one.agent, one.text)
        self._say(f"Your schedule wrote to {one.agent}")
