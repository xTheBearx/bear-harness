"""Outside agents in the window: set up, change and keep what they know."""

from __future__ import annotations

from .driver import Driver
from .outside_about import PLAN, SILENT
from .outside_jobs import OutsideJobs
from .outside_service import OutsideSetup
from .outside_setup import OutsideWindow
from .team import AgentProfile, save_team
from .window_memory import NOTE


def outside_cost(agent: AgentProfile, today: dict) -> str:
    """What it says it cost today, for the list."""
    if agent.outside.plan:
        return PLAN
    return str(today[agent.name]) if agent.name in today else SILENT


class OutsideMixin:
    """They stand beside the other agents, without a page."""

    def _start_outside(self) -> None:
        self.outside_jobs = OutsideJobs(self.backend)
        self.outside_form: OutsideWindow | None = None
        self.backend.session_kept.connect(self._session_kept)

    def new_outside_agent(self, agent: AgentProfile | None = None) -> None:
        """Set up an agent, or change this one."""
        if not self.outside_form:
            self.outside_form = OutsideWindow(self, agent)
            self.outside_form.show()
        self.outside_form.raise_()
        self.outside_form.activateWindow()

    def change_outside(self, agent: AgentProfile) -> None:
        page = self._page_of(agent)
        if not (page and page.conversation.busy):
            self.new_outside_agent(agent)

    def change_outside_agent(
        self, agent: AgentProfile, setup: OutsideSetup
    ) -> None:
        """Start another program for it. Raises ValueError or OSError."""
        page = self._page_of(agent)
        if page and page.conversation.busy:
            raise ValueError(f"{agent.name} is at work. Press Stop first.")
        setup.go_on_from(agent.outside)
        agent.outside, agent.site = setup, setup.label
        if page:
            self._replace(page, agent.open_site())
        save_team(self.team)
        self._show_agents_state()

    def _session_kept(self, driver: Driver) -> None:
        """Save which conversation it goes on with after a restart."""
        pages = (p for p in self.browser.pages() if p.driver is driver)
        page = next(pages, None)
        if self._closing or not page:
            return
        page.conversation.put_card(NOTE, None)
        if page.agent.kept:
            try:
                save_team(self.team)
            except OSError as e:
                self._say(f"This could not be saved: {e}", "warn")
        self._show_agents_state()
