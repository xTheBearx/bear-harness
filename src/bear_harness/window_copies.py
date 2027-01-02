"""Copies of the project in the window: who has one, and what is in it."""

from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout, QWidget

from .conversation import ChangesCard
from .copy_desk import Ignored, Seat
from .copy_facts import news
from .copy_ignored import IgnoredWindow
from .copy_merge import Answer, Item
from .copy_shelf import CopyInfo, new_id
from .copy_view import files
from .copy_window import CopyWindow
from .team import AgentProfile
from .theme import button, row, wrapped
from .tools import Change

LEFT = "left copies"  # the card that says that there are some


class CopiesMixin:
    """Only what the user does here puts something into the project."""

    def _start_copies(self) -> None:
        self.copies: dict[str, CopyInfo] = {}
        self.copy_window: CopyWindow | None = None
        desk = self.backend.copies
        desk.known.connect(self._copies_known)
        desk.told.connect(self._copy_told)
        desk.gone.connect(self._copy_gone)
        desk.reviewed.connect(self._copy_reviewed)
        desk.brought.connect(self._copy_brought)
        desk.undone.connect(self._copy_undone)
        desk.ignored.connect(self._show_ignored)
        desk.refused.connect(self._copy_refused)
        self.agents.copies.clicked.connect(lambda: self.show_copies())

    # --- who works where ------------------------------------------------------

    def set_own_copy(self, agent: AgentProfile, on: bool) -> None:
        """Let an agent work in a copy from its next request on, or in the
        project folder again. Its copy stays as it is then."""
        page = self._page_of(agent)
        if not (page and page.conversation.busy):
            agent.own_copy = on
            agent.copy_id = agent.copy_id or new_id(agent.name)
            self.tell_seat(agent)
            try:
                self._keep_agents(agent)
            except OSError as e:
                self._say(f"This could not be saved: {e}", "warn")
        self._show_agents_state()

    def begin_copy(self, name: str, wanted: bool) -> None:
        """A new agent is there, and it is to have a copy."""
        agent = self._known_agents().get(name)
        if agent and wanted:
            self.set_own_copy(agent, True)

    def tell_seat(self, agent: AgentProfile) -> None:
        """Let the chat of an agent know where it works."""
        seat = Seat(agent.copy_id, agent.name) if agent.own_copy else None
        if page := self._page_of(agent):
            self.backend.copies.set_seat(page.driver, seat)

    def name_copy(self, agent: AgentProfile) -> None:
        """An agent has another name."""
        self.tell_seat(agent)
        if agent.copy_id:
            self.backend.copies.rename(agent.copy_id, agent.name)

    def has_copy(self, name: str) -> bool:
        agent = self._known_agents().get(name)
        return bool(agent and agent.own_copy and agent.copy_id in self.copies)

    def pass_copy(self, old: str, new: str) -> str:
        """Let one agent go on in the copy of another. Returns why not, if it
        cannot be done."""
        for name in (old, new):
            if self.is_at_work(name):
                return f"{name} is at work. Wait until it is done."
        try:
            self._swap_copies(old, new)
        except OSError as e:
            return f"This could not be saved: {e}"
        return ""

    def _swap_copies(self, old: str, new: str) -> None:
        agents = self._known_agents()
        one, two = agents[old], agents[new]
        one.copy_id, two.copy_id = two.copy_id, one.copy_id
        one.copy_id = one.copy_id or new_id(old)
        two.own_copy = True
        for agent in (one, two):
            self.name_copy(agent)
        self._keep_agents(one, two)

    def say_where(self, card: ChangesCard, driver) -> None:
        """Changes in a copy are not in the project yet."""
        if card.changes[0].path.is_relative_to(self.project):
            return
        pages = (p for p in self.browser.pages() if p.driver is driver)
        number = next((p.agent.copy_id for p in pages), "")
        card.are_in_copy(lambda: self.show_copies(number))

    def _copy_owners(self) -> dict[str, AgentProfile]:
        agents = [p.agent for p in self.browser.pages()] + self.team
        return {a.copy_id: a for a in agents if a.copy_id}

    def owner_of(self, number: str) -> str:
        owner = self._copy_owners().get(number)
        return owner.name if owner else ""

    def at_work_in(self, number: str) -> str:
        """The agent that works in this copy right now, if there is one."""
        owner = self._copy_owners().get(number)
        busy = owner and owner.own_copy and self.is_at_work(owner.name)
        return owner.name if busy else ""

    def copy_news(self, agent: AgentProfile) -> str:
        return news(self.copies.get(agent.copy_id))

    # --- what is known of them ------------------------------------------------

    def _copies_known(self, infos: list[CopyInfo]) -> None:
        self.copies = {info.id: info for info in infos}
        self._show_copies_state()
        self._offer_left()

    def _copy_told(self, info: CopyInfo) -> None:
        old = self.copies.get(info.id)
        if old and not info.size:
            info = CopyInfo(**{**vars(info), "size": old.size})
        self.copies[info.id] = info
        self._show_copies_state()

    def _copy_gone(self, number: str) -> None:
        self.copies.pop(number, None)
        self._show_copies_state()
        if self.copy_window:
            self.copy_window.say("✓ The copy is gone", "pass")

    def _show_copies_state(self) -> None:
        if self._closing:
            return
        if self.copy_window:
            self.copy_window.show_copies(self.copies)
        self._show_agents_state()

    def _offer_left(self) -> None:
        """Say that there is work of agents that are gone."""
        if self._closing or not self._chat:
            return
        owners = self._copy_owners()
        left = [
            c
            for c in self.copies.values()
            if c.id not in owners and (c.changed or c.problem)
        ]
        talk = self._chat.conversation
        if not left:
            talk.put_card(LEFT, None)
            return
        count = sum(len(c.changed) for c in left)
        names = ", ".join(c.agent for c in left)
        card = wrapped(
            f"There is a copy of this project from {names}, without an agent. "
            f"{files(count)} in it did not go into the project. Nothing is "
            "deleted until you say so."
        )
        look = button("Look at it", lambda: self.show_copies(left[0].id))
        talk.put_card(LEFT, _with_button(card, look))

    # --- the window -----------------------------------------------------------

    def show_copies(self, which: AgentProfile | str = "") -> None:
        number = which if isinstance(which, str) else which.copy_id
        if not self.copy_window:
            self.copy_window = CopyWindow(self, self.copies, number)
            self.copy_window.show()
        elif number:
            self.copy_window.show_copies(self.copies, number)
        self.copy_window.raise_()
        self.copy_window.activateWindow()

    def look_at_copy(self, number: str) -> None:
        self.backend.copies.review(number)
        self.backend.copies.measure(number)

    def _copy_reviewed(self, number: str, items: list[Item]) -> None:
        if self.copy_window:
            self.copy_window.show_items(number, items)

    def _copy_refused(self, number: str, why: str) -> None:
        if self.copy_window:
            self.copy_window.refuse(number, why)
            self.look_at_copy(number)
        elif not self._closing:
            self._say(why, "warn")

    # --- into the project -----------------------------------------------------

    def _may_write(self, names: set[str]) -> bool:
        """Whether nothing of the user is in the way."""
        if self.git.writing or self.git.conflict.dirty():
            self.copy_window.say(
                "Finish the Git operation or stage your edited result first.",
                "warn",
            )
            return False
        dirty = [e for e in self.editor.editors() if e.dirty]
        if not any(str(e.path) in names for e in dirty):
            return True
        if self.editor.settle_unsaved("The same files are to be brought in."):
            self.copy_window.look_again()
            self.copy_window.say("Your edits come first. Look again.", "warn")
        return False

    def bring_in(
        self, number: str, items: list[Item], answers: dict[str, Answer]
    ) -> bool:
        names = {str(self.project / i.name) for i in items}
        if not self._may_write(names):
            return False
        self.backend.copies.bring(number, items, answers)
        return True

    def undo_bring(self, number: str) -> bool:
        if not self._may_write({str(e.path) for e in self.editor.editors()}):
            return False
        self.backend.copies.undo(number)
        return True

    def throw_copy_away(self, number: str, known: list[str]) -> None:
        self.backend.copies.throw_away(number, known)

    def _copy_brought(self, number: str, changes: list[Change]) -> None:
        self._project_changed(changes)
        text = f"You brought {files(len(changes))} into the project"
        self._tell_in_chat(number, text, changes)
        if self.copy_window:
            self.copy_window.brought(number, len(changes))

    def _copy_undone(self, number: str, changes: list[Change]) -> None:
        self._project_changed(changes)
        text = f"You took {files(len(changes))} out of the project again"
        self._tell_in_chat(number, text, changes)
        if self.copy_window:
            self.copy_window.undone(number)

    def _tell_in_chat(self, number: str, text: str, changes) -> None:
        owner = self._copy_owners().get(number)
        if owner and (page := self._page_of(owner)):
            names = "\n".join(c.name for c in changes)
            self.assistant.add_did(text, names, True, page.conversation)

    def _project_changed(self, changes: list[Change]) -> None:
        for change in changes:
            self.editor.show_disk(change.path)
        self.editor.refresh_files_async()
        if self.git.active:
            self.git.refresh()

    # --- files that Git ignores -----------------------------------------------

    def choose_ignored(self, number: str) -> None:
        self.backend.copies.list_ignored(number)

    def _show_ignored(self, found: list[Ignored]) -> None:
        if not (parent := self.copy_window):
            return
        desk, number = self.backend.copies, parent.id
        window = IgnoredWindow(
            parent, found, lambda names: desk.choose_ignored(number, names)
        )
        window.open()


def _with_button(words, control):
    """A card with a few words and what can be done."""
    card = QWidget()
    column = QVBoxLayout(card)
    column.setContentsMargins(0, 0, 0, 0)
    column.addWidget(words)
    column.addLayout(row(control, None))
    return card
