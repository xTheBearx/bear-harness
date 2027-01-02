"""Change what is set for an agent, whether its chat is open or not."""

from __future__ import annotations

from PySide6.QtCore import QPoint

from .agent_about import AboutAgent, Facts
from .agent_settings import AgentSettings
from .browser_pane import AwayTab
from .roles import role_problem
from .sites import Site, SiteError, load_site
from .spending import spending
from .team import AgentProfile, forget_name, name_problem, save_team
from .window_api import cost_today


class SettingsMixin:
    """The About page and the windows that show the same for any agent."""

    def connect_settings(self, about: AboutAgent) -> None:
        """Let a page with settings act on the agent that it shows."""
        about.saved.connect(lambda new: self.save_settings(about, new))
        about.send_chosen.connect(
            lambda submit: self.set_submit(submit, about.agent.site)
        )
        about.page_wanted.connect(
            lambda: self.show_page(self._page_of(about.agent))
        )
        about.removed.connect(lambda: self.remove_agent(about.agent))
        about.api.changed.connect(lambda: self.change_api(about.agent))
        about.outside.changed.connect(lambda: self.change_outside(about.agent))
        about.api.limited.connect(self.set_spending_limit)
        about.stands.moved.connect(
            lambda lead: self.put_under(about.agent.name, lead)
        )
        about.stands.arranged.connect(
            lambda: self.arrange_agents(about.agent.name)
        )
        about.stands.taken_back.connect(
            lambda: self.take_back(about.agent.name)
        )
        about.copy.chosen.connect(lambda on: self.set_own_copy(about.agent, on))
        about.copy.wanted.connect(lambda: self.show_copies(about.agent))

    def show_settings(self, agent: AgentProfile) -> None:
        """Open the window with the settings of an agent."""
        windows = (w for w in self.settings_windows if w.agent is agent)
        window = next(windows, None)
        if not window:
            window = AgentSettings(self, agent)
            self.settings_windows.append(window)
            self.connect_settings(window.about)
            self._fill_settings(window.about, agent)
            window.fit()
            window.show()
        window.raise_()
        window.activateWindow()
        window.about.name.setFocus()

    def named_menu(self, name: str, place: QPoint) -> None:
        """The menu of an agent, where only its name is known."""
        if agent := self._known_agents().get(name):
            self._agent_menu(self._page_of(agent) or agent, place)

    def _tab_menu(self, page, place: QPoint) -> None:
        if page in self.browser.pages():
            self._agent_menu(page, place)

    def _show_settings(self) -> None:
        """Bring the About page and the open windows up to date."""
        self._fill_settings(self.assistant.about, self._chat.agent)
        known = [*self.team, *(p.agent for p in self.browser.pages())]
        for window in list(self.settings_windows):
            if any(window.agent is one for one in known):
                window.setWindowTitle(f"Settings of {window.agent.name}")
                self._fill_settings(window.about, window.agent)
            else:
                window.reject()  # it was removed

    def _fill_settings(self, about: AboutAgent, agent: AgentProfile) -> None:
        page, now = self._page_of(agent), spending()
        site = self.site_of(page) if page else self._saved_site(agent)
        about.show_agent(agent, site, bool(page))
        cost = cost_today(agent, now.agents)
        about.api.show_agent(agent, cost, now)
        about.outside.show_agent(agent, cost)
        about.stands.show_place(agent.name, self.agent_tree())
        about.copy.setEnabled(bool(agent.site or agent.pageless))
        busy = bool(page and page.conversation.busy)
        about.api.show_busy(busy)
        about.outside.show_busy(busy)
        about.copy.show_copy(agent, self.copies.get(agent.copy_id), busy)

    def _saved_site(self, agent: AgentProfile) -> Site | None:
        if agent.pageless:
            return None
        try:
            return self.known.get(agent.site) or load_site(agent.site)
        except SiteError:
            return None  # opening the agent says what is wrong with it

    # --- saving ---------------------------------------------------------------

    def rename_agent(self, name: str, task: str) -> None:
        """Save the name and the task of the agent in front."""
        about, agent = self.assistant.about, self._chat.agent
        about.agent = agent
        self.save_settings(about, Facts(name, task, agent.site, agent.duty))

    def save_settings(self, about: AboutAgent, new: Facts) -> None:
        """Save what was filled in on a page with settings."""
        agent = about.agent
        try:
            target = self._target(agent, new.site)
            self._change_agent(agent, new)
            if target:
                self._move_agent(agent, target)
        except (ValueError, SiteError) as e:
            about.show_problem(str(e))
            return
        except OSError as e:
            about.show_problem(f"This could not be saved: {e}")
            return
        about.agent = None  # show it as it is now
        self._show_agents_state()

    def _change_agent(self, agent: AgentProfile, new: Facts) -> None:
        """Raises ValueError or OSError."""
        name = new.name
        problem = name_problem(name, self._names(agent))
        if problem := problem or role_problem(new.duty):
            raise ValueError(problem)
        self._rename_spender(agent.name, name)
        post = self.backend.post
        post.ask(post.rename, agent.name, name)
        forget_name(self.team, agent.name, name)
        self.schedules.rename(agent.name, name)
        agent.name, agent.task, agent.duty = name, new.task, new.duty
        self.name_copy(agent)
        if page := self._page_of(agent):
            self.keep_agent(page)
        else:
            save_team(self.team)

    def _target(self, agent: AgentProfile, name: str) -> Site | None:
        """The website that an agent is to move to, if it is another one.
        Raises ValueError or SiteError if it cannot go there."""
        if agent.pageless or not agent.kept or name == agent.site:
            return None
        page = self._page_of(agent)
        site = self.known.get(name) or load_site(name)
        if page and page.conversation.busy:
            raise ValueError(f"{agent.name} is at work. Press Stop first.")
        away: AwayTab | None = self._away(name)
        if page and away and site.open_in != "copy":
            raise ValueError(
                f"{name} has one window, and {away.agent.name} works there. "
                "Close that chat first."
            )
        return site

    def _move_agent(self, agent: AgentProfile, site: Site) -> None:
        """Let an agent work on another website, in a new chat."""
        if page := self._page_of(agent):
            self._replace(page, site)
            self._fill_sites()
        else:
            agent.site = site.name
            save_team(self.team)
