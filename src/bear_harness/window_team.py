"""Work of several agents: hand-overs, questions to all, rooms and tasks."""

from __future__ import annotations

from .ask_window import AskSeveral
from .hand_window import HandOver
from .room_store import Room
from .room_window import RoomWindow
from .task_store import Task
from .tools import ToolError


class TeamMixin:
    """What the user does here goes out as a message of the user."""

    def _start_team(self) -> None:
        self.asking: AskSeveral | None = None
        self.handing: HandOver | None = None
        post, rooms = self.backend.post, self.agents.rooms
        post.briefed.connect(self._briefed)
        post.tasks.changed.connect(self._tasks_changed)
        post.rooms.changed.connect(rooms.show_rooms)
        rooms.opened.connect(self.open_room)
        self.agents.several.clicked.connect(lambda: self.ask_several())
        rooms.written.connect(self.write_to)
        rooms.added.connect(self.add_task)
        rooms.started.connect(self.start_on_tasks)
        rooms.list.changed.connect(
            lambda number, state: post.ask(
                post.tasks.set_for_user, number, state
            )
        )
        rooms.list.removed.connect(
            lambda number: post.ask(post.tasks.remove, number)
        )

    def show_rooms(self) -> None:
        self.show_agents()
        self.agents.sections.setCurrentIndex(3)

    def _show_team(self) -> None:
        """Bring the rooms and the open windows up to date."""
        tree = self.agent_tree()
        people = {name: tree.led_by(name) for name in tree.places}
        self.agents.rooms.show_people({n: p for n, p in people.items() if p})
        if self.handing:
            self.handing.refresh()
        if self.asking:
            self.asking.show_names(list(self._known_agents()))

    def _show_team_mail(self) -> None:
        self.agents.rooms.show_mail(self.mail)
        if self.asking:
            self.asking.show_mail(self.mail)

    # --- messages of the user -------------------------------------------------

    def is_at_work(self, name: str) -> bool:
        agent = self._known_agents().get(name)
        page = self._page_of(agent) if agent else None
        return bool(page and page.conversation.busy)

    def stop_agent(self, name: str) -> None:
        agent = self._known_agents().get(name)
        if page := agent and self._page_of(agent):
            self.backend.stop(page.driver)

    def write_to(self, names: list[str], text: str, ask=False) -> None:
        """Write to these agents. Those that are not open are opened, as
        nothing reaches them otherwise."""
        for name in names:
            self._wake(name)
        post = self.backend.post
        post.ask(post.write_to, names, text, ask)

    def _wake(self, name: str) -> None:
        """Open the chat of an agent behind what the user looks at."""
        agent = self._known_agents().get(name)
        if not agent or self._page_of(agent):
            return
        if page := self._open_agent(agent):
            if site := self.site_of(page):
                self.backend.open_behind(site, page.driver)
            self._show_agents_state()

    # --- asking several -------------------------------------------------------

    def ask_several(self) -> None:
        if not self.asking:
            self.asking = AskSeveral(self, list(self._known_agents()))
            self.asking.show()
        self.asking.raise_()
        self.asking.activateWindow()

    def ask_agents(self, names: list[str], text: str) -> None:
        self.write_to(names, text, True)

    def choose_answer(self, number: int) -> None:
        post = self.backend.post
        post.ask(post.choose, number)

    # --- handing over ---------------------------------------------------------

    def hand_over(self, name: str) -> None:
        """Let the user hand the work of an agent to another one."""
        others = [n for n in self._known_agents() if n != name]
        if not others:
            self._say("There is no other agent yet. Add one first.", "warn")
            return
        if self.handing:
            self.handing.reject()
        self.handing = HandOver(self, name, others)
        self.handing.show()
        self.handing.raise_()

    def ask_for_brief(self, name: str) -> None:
        post = self.backend.post
        post.ask(post.tell_brief, name)

    def _briefed(self, name: str, text: str) -> None:
        if self.handing and self.handing.name == name:
            self.handing.show_brief(text)

    # --- rooms ----------------------------------------------------------------

    def open_room(self, lead: str) -> None:
        room = self.agents.rooms.rooms.get(lead, Room(lead))
        window = RoomWindow(self, room)
        window.finished.connect(window.deleteLater)
        window.open()

    def set_room(self, room: Room) -> None:
        post = self.backend.post
        post.ask(post.rooms.set, room)

    # --- tasks ----------------------------------------------------------------

    def _tasks_changed(self, tasks: list[Task]) -> None:
        self.agents.rooms.show_tasks(tasks)

    def add_task(self, lead: str, text: str) -> None:
        tasks = self.backend.post.tasks

        def add() -> None:
            try:
                tasks.add(lead, text)
            except ToolError as e:
                self.backend.fail(str(e))

        self.backend.post.ask(add)

    def start_on_tasks(self, lead: str) -> None:
        for name in self.agent_tree().led_by(lead):
            self._wake(name)
        post = self.backend.post
        post.ask(post.tasks.start_work, lead)
