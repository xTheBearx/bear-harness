"""The hierarchy in the window: who leads whom, decisions and new agents."""

from __future__ import annotations

from dataclasses import replace

from .agent_table import Row
from .arrange_window import ArrangeWindow
from .decision_card import DecisionCard
from .driver import Driver
from .hierarchy import STARTED, Tree
from .mail_store import Decision
from .sites import SiteError
from .team import AgentProfile, name_problem, save_team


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
        place = self.assistant.about.stands
        place.arranged.connect(self.arrange_agents)
        place.taken_back.connect(lambda: self.take_back(self._chat.agent.name))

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

    def set_lead(self, name: str, lead: str) -> None:
        """Raises ValueError for a circle, or OSError."""
        agents = self._known_agents()
        if name not in agents or (lead and lead not in agents):
            return
        if lead and self.agent_tree().circle(name, lead):
            raise ValueError(
                f"{lead} is under {name}, so it cannot lead {name}."
            )
        agents[name].lead = lead
        self._keep_agents(agents[name], agents.get(lead))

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
        self.assistant.about.stands.show_place(self._chat.agent.name, tree)
        self.agents.decisions.show_leads(
            {
                name
                for name, place in tree.places.items()
                if tree.led_by(name)
                and (place.may("edits") or place.may("commands"))
            }
        )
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
        if site.open_in not in ("api", "app"):
            raise ValueError(f"{site.name} has room for one agent only.")
        agent = AgentProfile(name, site.name, task, api=boss.api)
        agent.lead, agent.started = lead, True
        page = self._open(site, agent=agent)
        self.backend.open_behind(site, page.driver)
        self.keep_agent(page)
        self._say(f"{lead} started {name}")
