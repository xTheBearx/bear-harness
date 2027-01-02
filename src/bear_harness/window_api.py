"""Agents that work through an API: set up, change and count their cost."""

from __future__ import annotations

from .api_jobs import ApiJobs
from .api_service import ApiSetup, api_site
from .api_setup import ApiWindow
from .browser_pane import AwayTab
from .spending import rename_spender, set_limit, spending
from .team import AgentProfile, name_problem, save_team


def cost_today(agent: AgentProfile, today: dict) -> str:
    """What an agent spent, for the list. A website does not say."""
    if not agent.api:
        return "not measured"
    if agent.api.local:
        return "free"
    return str(today[agent.name]) if agent.name in today else "$0.00"


class ApiMixin:
    """They stand beside the website agents, without a page."""

    def _start_api(self) -> None:
        self.api_jobs = ApiJobs(self.backend)
        self.api_setup: ApiWindow | None = None
        self.backend.spent.connect(self._show_agents_state)

    def new_api_agent(self, page: AwayTab | None = None) -> None:
        """Set up an agent, or change the one of this page."""
        if not self.api_setup:
            self.api_setup = ApiWindow(self, page)
            self.api_setup.show()
        self.api_setup.raise_()
        self.api_setup.activateWindow()

    def change_api(self) -> None:
        if self._chat.agent.api and not self._busy:
            self.new_api_agent(self._chat)

    def agent_problem(self, name: str) -> str:
        return name_problem(name, self._names())

    def add_api_agent(self, agent: AgentProfile) -> None:
        """Add an agent and talk to it. Raises OSError."""
        site = api_site(agent.api)
        agent.site = site.name
        page = self._open(site, agent=agent)
        self.use_page(page)
        self.keep_agent(page)

    def change_api_agent(self, page: AwayTab, setup: ApiSetup) -> None:
        """Use another model, address or key. Raises ValueError or OSError.

        The chat starts again, as another model may not be able to read it.
        """
        agent = page.agent
        if page.conversation.busy:
            raise ValueError(f"{agent.name} is at work. Press Stop first.")
        agent.api, agent.site = setup, setup.label
        if page in self.browser.pages():
            self._replace(page, api_site(setup))
        save_team(self.team)
        self._show_agents_state()

    def set_spending_limit(self, dollars: float) -> None:
        try:
            set_limit(dollars)
        except OSError as e:
            self._say(f"This could not be saved: {e}", "warn")
        self._show_agents_state()

    def _rename_spender(self, old: str, new: str) -> None:
        try:
            rename_spender(old, new)
        except OSError as e:
            self._say(f"This could not be saved: {e}", "warn")

    def _show_spending(self, agent: AgentProfile) -> None:
        now = spending()
        self.assistant.about.api.show_agent(
            agent, cost_today(agent, now.agents), now
        )
