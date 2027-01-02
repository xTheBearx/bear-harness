"""The window that sets up a website agent, and what it does to the chats."""

from __future__ import annotations

from .agent_setup import SetupWindow
from .agent_steps import Choice
from .browser_pane import AwayTab
from .team import AgentProfile, name_problem
from .webview import WebTab

Page = WebTab | AwayTab


class SetupMixin:
    """Open the page of an agent that is being set up, and test it."""

    def new_agent(self) -> None:
        if self.setup and self.setup.ready:
            self.setup.reject()  # that one is done, and this is another
        if not self.setup:
            site = self._chat.site_name if self._chat else ""
            self.setup = SetupWindow(self, site or "duck")
            self.setup.show()
        self.setup.raise_()
        self.setup.activateWindow()

    def begin_agent(self, choice: Choice, old: Page | None) -> Page:
        """The page for an agent being set up. Raises ValueError, SiteError
        or OSError if what was filled in cannot be used."""
        site = choice.site
        same = old is not None and old.site_name == site.name
        self._check_choice(choice, old, same)
        if choice.changed and site.name not in self.known:
            site.save()
        if choice.new_site:
            self._fill_sites()
        if same:
            page = old
            page.agent.name, page.agent.task = choice.name, choice.task
            page.agent.duty = choice.duty
        else:
            agent = AgentProfile(choice.name, site.name, choice.task)
            agent.duty = choice.duty
            page = self._open(self.known.get(site.name, site), agent=agent)
        self.set_submit(site.submit, site.name)
        return page

    def _check_choice(self, choice: Choice, old: Page | None, same: bool):
        mine = old.agent if old else None
        if problem := name_problem(choice.name, self._names(mine)):
            raise ValueError(problem)
        site = choice.site
        if site.open_in != "app" and not same and self._away(site.name):
            raise ValueError(
                f"{site.name} has one window here, which is in use. Close "
                "that chat first, or choose another website."
            )

    def test_agent(self, page: Page) -> None:
        self._working(True, page.driver)
        self.backend.test(page.driver)

    def pick_part(self, part: str) -> None:
        """Pick on the page being set up, which is in front."""
        self.use_page(self.setup.page)
        self._pick(part)

    def _tested(self, text: str, ok: bool, driver) -> None:
        if self.setup and self.setup.page and self.setup.page.driver is driver:
            self.setup.tested(text, ok)
