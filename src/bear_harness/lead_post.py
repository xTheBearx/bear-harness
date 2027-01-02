"""What leads do with the agents under them, in the background thread."""

from __future__ import annotations

from PySide6.QtCore import Signal

from .hierarchy import Place
from .lead_desk import LeadDesk
from .mail_book import MailBook, Member
from .mail_store import Message
from .moves import Moves
from .room_desk import RoomDesk
from .task_desk import TaskDesk
from .tools import ToolError


class LeadPost(Moves, MailBook):
    # A lead wants a new agent: the name of the lead, a name and a task.
    start_wanted = Signal(str, str, str)

    def __init__(self, backend) -> None:
        super().__init__(backend)
        self.desk = LeadDesk(self)
        self.tasks = TaskDesk(self)
        self.rooms = RoomDesk(self)
        self._handed: dict[str, list[int]] = {}  # receiver -> not ended yet
        self._stopped: set[str] = set()  # agents that the user stopped
        # Notes on their way, by who gets them and the agent they are about,
        # each with what held before.
        self._news: dict[tuple[str, str], tuple[int, object]] = {}

    def place_of(self, name: str) -> Place:
        return self.tree.places.get(name, Place())

    def runner_of(self, member: Member):
        """The runner of an agent whose chat is open."""
        runner = self.backend._runners.get(member.driver)
        return runner if runner and runner.chat else None

    def is_stopped(self, name: str) -> bool:
        return name in self._stopped

    def holds(self, name: str, number: int) -> bool:
        """Whether an agent was given this message in the turn it is in."""
        return number in self._handed.get(name, [])

    def set_team(self, members: list[Member]) -> None:
        super().set_team(members)
        self.desk.check()
        self.tasks.check()

    def set_rules(self, rules) -> None:
        store = self.store
        super().set_rules(rules)
        if self.store is not store:
            self.tasks.move_to_new_store()
            self.rooms.move_to_new_store()
        self.desk.check()

    def set_project(self, project) -> None:
        new = str(project) != self.project
        super().set_project(project)
        if new:
            self.tasks.load()
            self.rooms.load()
        self.desk.loaded.emit(self.store.decisions(self.project))

    def rename(self, old: str, new: str) -> None:
        super().rename(old, new)
        for waiting in self.desk.waiting.values():
            waiting.asker = new if waiting.asker == old else waiting.asker
            waiting.decider = new if waiting.decider == old else waiting.decider
        self.desk.loaded.emit(self.store.decisions(self.project))
        self.tasks.rename(old, new)
        self.rooms.rename(old, new)

    def forget(self, name: str) -> None:
        self.forget_moves(name)
        super().forget(name)
        self.tasks.forget(name)
        self.rooms.forget(name)
        self.desk.loaded.emit(self.store.decisions(self.project))

    def stop_agent(self, lead: str, name: str) -> str:
        """Raises ToolError unless the lead may stop this agent."""
        member = self.member(name)
        below = member and member.name in self.tree.below(lead)
        if not below or not self.place_of(lead).may("steer"):
            raise ToolError(f"You may not stop {name}.")
        runner = self.runner_of(member)
        if not runner or not runner.turn:
            return f"{member.name} is not at work."
        runner.stop(lead)
        return (
            f"{member.name} stops now. What it has done so far stays. Write "
            "to it what to do instead."
        )

    def start_agent(self, lead: str, name: str, task: str) -> str:
        """Raises ToolError unless the lead may start agents. The window,
        which knows all agents, checks the number and the name."""
        if not self.place_of(lead).may("start"):
            raise ToolError("You may not start agents.")
        task = " ".join(task.split())
        if not task or len(task) > 500:
            raise ToolError("Describe its task in 1 to 500 characters.")
        self.start_wanted.emit(lead, name.strip(), task)
        return (
            f"{name.strip()} is being started. You get a message when it is "
            "there, or why it is not. End your turn to read it."
        )

    def tell(self, name: str, text: str) -> Message | None:
        """A message from Bear Harness itself, which starts a turn of the
        agent unless the user stopped it."""
        if not self.member(name):
            return None
        try:
            return self._put(Message("", name, text, "notice"))
        except ToolError as e:
            self.backend.fail(str(e))
            return None
