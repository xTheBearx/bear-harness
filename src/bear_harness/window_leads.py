"""The hierarchy in the window: who leads whom, decisions and new agents."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox

from .agent_roles import LeadField
from .agent_table import Row
from .arrange_window import ArrangeWindow
from .decision_card import DecisionCard
from .driver import Driver
from .frames import Notice
from .hierarchy import STARTED, Tree
from .mail_store import Decision
from .sites import PAGELESS, SiteError
from .team import AgentProfile, name_problem, save_team


def allowed(lead: str, tree: Tree) -> str:
    """What a lead decides for an agent that is put under it."""
    place = tree.places[lead]
    rights = [what for what in ("edits", "commands") if place.may(what)]
    if not rights:
        return "You still decide its requests."
    rest = "" if len(rights) == 2 else " The rest comes to you."
    return f"{lead} may approve its {' and '.join(rights)}.{rest}"


def while_at_work(old: str, lead: str) -> str:
    """What becomes of the work of an agent that is moved."""
    text = (
        "It goes on with what it is doing, and its answer still goes to "
        "whoever asked for it. "
    )
    if not old:
        return text + "A request that waits for you stays with you."
    if not lead:
        return text + f"A request that waits for {old} comes to you."
    return text + (
        f"A request that waits for {old} goes to {lead}, or to you if {lead} "
        "may not decide it."
    )


class LeadsMixin:
    """Only what the user does here changes a lead or its rights."""

    def _start_leads(self) -> None:
        self.decisions: list[Decision] = []
        self.arranging: ArrangeWindow | None = None
        post, view = self.backend.post, self.agents
        post.desk.decided.connect(self._decided)
        post.desk.loaded.connect(self._decisions_loaded)
        post.start_wanted.connect(self._start_agent)
        view.arrange.clicked.connect(lambda: self.arrange_agents())
        view.decisions.taken_back.connect(self.take_back)
        self.assistant.take_over.connect(
            lambda number: post.ask(post.desk.take_over, number)
        )
        view.table.verdict = self.can_lead
        view.table.hinted.connect(self._hint_drop)
        view.table.moved.connect(self.put_under)

    # --- who leads whom -------------------------------------------------------

    def _known_agents(self) -> dict[str, AgentProfile]:
        pages = [p.agent for p in self.browser.pages() if p.site_name]
        return {a.name: a for a in [*self.team, *pages]}

    def agent_tree(self) -> Tree:
        return Tree({n: a.place for n, a in self._known_agents().items()})

    def _under_leads(self, rows: list[Row]) -> list[Row]:
        """Each agent comes after its lead, one step further in."""
        tree = self.agent_tree()
        found: list[Row] = []

        def add(lead: str, depth: int) -> None:
            for one in rows:
                if next(iter(tree.above(one.name)), "") == lead:
                    found.append(replace(one, depth=depth))
                    add(one.name, depth + 1)

        add("", 0)
        return found

    def arrange_agents(self, name: str = "") -> None:
        if not self.arranging:
            name = name or self._chat.agent.name
            self.arranging = ArrangeWindow(self, name)
            self.arranging.finished.connect(self._arranged)
            self.arranging.show()
        self.arranging.raise_()
        self.arranging.activateWindow()

    def _arranged(self) -> None:
        self.arranging.deleteLater()
        self.arranging = None

    def set_lead(self, name: str, lead: str, is_new: bool = False) -> None:
        """Change it without asking, and tell the agents. Raises ValueError
        for a circle, or OSError."""
        agents = self._known_agents()
        if name not in agents or (lead and lead not in agents):
            return
        if lead and self.agent_tree().circle(name, lead):
            raise ValueError(
                f"{lead} is under {name}, so it cannot lead {name}."
            )
        old = next(iter(self.agent_tree().above(name)), "")
        agents[name].lead = lead
        try:
            self._keep_agents(agents[name], agents.get(lead))
        finally:  # it counts now, also if it could not be saved
            post = self.backend.post
            post.ask(post.lead_changed, name, old, lead, is_new)

    def can_lead(self, name: str, lead: str) -> tuple[bool, str]:
        """Whether an agent can report to another, or to the user without
        one, and what that means in words."""
        agents, tree = self._known_agents(), self.agent_tree()
        if name not in agents or (lead and lead not in agents):
            return False, "An agent needs a website before it has a place."
        if name == lead:
            return False, ""
        if next(iter(tree.above(name)), "") == lead:
            return False, f"{name} reports to {lead or 'you'} already."
        if lead and tree.circle(name, lead):
            return False, f"{lead} is under {name}, so it cannot lead {name}."
        if not lead:
            return True, f"{name} reports to you. You decide its requests."
        return True, f"{name} reports to {lead}. {allowed(lead, tree)}"

    def _hint_drop(self, words: str, can: bool) -> None:
        if words:
            self._say(words, "accent" if can else "warn")
        else:
            self._check()

    def offer_leads(self, field: LeadField) -> None:
        """Let a new agent start under one that is there."""
        tree = self.agent_tree()
        field.words = lambda lead: lead and allowed(lead, tree)
        field.offer(list(tree.places), "")

    def begin_under(self, name: str, lead: str) -> None:
        """A new agent is there. Raises OSError."""
        if lead and lead in self._known_agents():
            self.set_lead(name, lead, True)

    def put_under(self, name: str, lead: str) -> str:
        """Change who leads an agent, wherever the user does that. Asks first
        if the agent is at work. Returns a problem, if there is one."""
        can, words = self.can_lead(name, lead)
        page = can and self._page_of(self._known_agents()[name])
        if page and page.conversation.busy:
            self._ask_to_move(name, lead)
            return ""
        return self._move_agent_to(name, lead, can, words)

    def _move_agent_to(
        self, name: str, lead: str, can: bool, words: str
    ) -> str:
        try:
            if can:
                self.set_lead(name, lead)
        except (ValueError, OSError) as e:
            can, words = False, str(e)
        self._say(words, "ok" if can else "warn")
        return "" if can else words

    def _ask_to_move(self, name: str, lead: str) -> None:
        old = next(iter(self.agent_tree().above(name)), "")
        where = f"Move it to {lead}?" if lead else "Let it report to you?"
        box = Notice(
            QApplication.activeWindow() or self,
            "Move an agent at work",
            f"{name} is at work. {where}",
        )
        box.setInformativeText(while_at_work(old, lead))
        move = box.addButton("Move it", QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        move.clicked.connect(
            lambda: self._move_agent_to(name, lead, *self.can_lead(name, lead))
        )
        box.finished.connect(lambda _result: self._show_places())
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.open()

    def _show_places(self) -> None:
        """Lists that were changed by hand show again what counts."""
        self._show_agents_state()
        if self.arranging:
            self.arranging.refresh()

    def add_leads(self, menu: QMenu, name: str) -> None:
        """Who this agent reports to, in its menu, for work without a mouse."""
        if name not in self._known_agents():
            return
        leads = menu.addMenu("Reports to")
        now = next(iter(self.agent_tree().above(name)), "")
        for lead in ("", *self._known_agents()):
            if lead != now and not self.can_lead(name, lead)[0]:
                continue
            action = leads.addAction(
                lead or "You", lambda lead=lead: self.put_under(name, lead)
            )
            action.setCheckable(True)
            action.setChecked(lead == now)
        menu.addAction("Arrange…", lambda: self.arrange_agents(name))

    def change_lead(self, name: str, values: dict) -> None:
        """Change the rights or the stand-in of an agent. Raises OSError."""
        agent = self._known_agents()[name]
        for field, value in values.items():
            setattr(agent, field, value)
        self._keep_agents(agent)

    def _keep_agents(self, *agents: AgentProfile | None) -> None:
        """What was set is kept for the next start, and counts now even if
        it could not be saved."""
        for agent in filter(None, agents):
            page = self._page_of(agent)
            if page and not agent.kept:
                self.keep_agent(page)
        self._show_agents_state()
        save_team(self.team)

    def _page_of(self, agent: AgentProfile):
        pages = self.browser.pages()
        return next((p for p in pages if p.agent is agent), None)

    def take_back(self, name: str) -> None:
        """This lead decides nothing any more. What it has goes to the user."""
        if not (agent := self._known_agents().get(name)):
            return
        rights = replace(agent.rights, edits=False, commands=False)
        try:
            self.change_lead(name, {"rights": rights})
        except OSError as e:
            self._say(f"This could not be saved: {e}", "warn")
            return
        self._say(f"{name} decides nothing any more. Requests come to you.")

    # --- decisions ------------------------------------------------------------

    def show_decisions(self) -> None:
        self.show_agents()
        self.agents.sections.setCurrentIndex(2)

    def _decisions_loaded(self, decisions: list[Decision]) -> None:
        self.decisions = decisions
        self.agents.decisions.show_decisions(decisions)

    def _decided(self, decision: Decision, driver: Driver) -> None:
        self.decisions.append(decision)
        self.agents.decisions.show_decisions(self.decisions)
        talk = self._talk(driver)
        if talk and decision.decider:
            card = DecisionCard(decision)
            card.taken_back.connect(self.take_back)
            talk.add(card)

    def _show_leads(self) -> None:
        """Bring what shows the hierarchy up to date."""
        tree = self.agent_tree()
        self.agents.decisions.show_leads(
            {
                name
                for name, place in tree.places.items()
                if tree.led_by(name)
                and (place.may("edits") or place.may("commands"))
            }
        )
        self._show_team()
        if self.arranging and self.arranging.places != tree.places:
            self.arranging.refresh()

    # --- agents that a lead starts --------------------------------------------

    def _start_agent(self, lead: str, name: str, task: str) -> None:
        post = self.backend.post
        try:
            self._start_under(lead, name, task)
            text = f"{name} is there now. Write to it what to do."
        except (ValueError, SiteError, OSError) as e:
            text = f"{name} was not started. {e}"
        post.ask(post.tell, lead, text)

    def _start_under(self, lead: str, name: str, task: str) -> None:
        """Raises ValueError, SiteError or OSError."""
        boss = self._known_agents().get(lead)
        if not boss or not boss.place.may("start"):
            raise ValueError("The user does not allow it.")
        mine = [a for a in self.team if a.started and a.lead == lead]
        if len(mine) >= STARTED:
            raise ValueError(f"You have {STARTED} agents already.")
        if problem := name_problem(name, self._names()):
            raise ValueError(problem)
        site = boss.open_site()
        if site.open_in not in (*PAGELESS, "app"):
            raise ValueError(f"{site.name} has room for one agent only.")
        agent = boss.another(name, task)
        agent.lead, agent.started = lead, True
        page = self._open(site, agent=agent)
        self.backend.open_behind(site, page.driver)
        self.keep_agent(page)
        self._say(f"{lead} started {name}")
