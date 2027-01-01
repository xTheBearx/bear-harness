"""The agents: who they are, their view and the windows of their pages."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QMenu, QMessageBox

from .agent_setup import SetupWindow
from .agent_steps import Choice
from .agent_table import Row
from .browser_pane import AwayTab
from .driver import WindowDriver
from .page_window import PageWindow
from .send_switch import WHO
from .sites import Site
from .team import AgentProfile, free_name, load_team, name_problem, save_team
from .webview import WebTab

Page = WebTab | AwayTab


class AgentsMixin:
    """Every open chat is an agent. Those with a name are kept."""

    def _load_team(self) -> None:
        self.page_windows: dict[Page, PageWindow] = {}
        self.setup: SetupWindow | None = None
        # Problems are told once there is a chat to show them in.
        self.team, problem = load_team()
        self._start_problems = [problem] if problem else []

    def _names(self, besides: AgentProfile | None = None) -> set[str]:
        known = [p.agent for p in self.browser.pages() if p.agent] + self.team
        return {a.name for a in known if a is not besides}

    def _new_agent(self, site: Site | None) -> AgentProfile:
        """Who works in a chat that was opened without more ado."""
        name = site.name if site else "browser"
        return AgentProfile(
            free_name(name, self._names()), name if site else ""
        )

    def site_of(self, page: Page) -> Site | None:
        return self.known.get(page.site_name)

    # --- the view -------------------------------------------------------------

    def show_agents(self) -> None:
        if self.agents not in self.tabs.pages():
            self.tabs.add(self.agents, "Agents")
        self.tabs.choose(self.agents)
        self.agents.table.setFocus()

    def _agent_rows(self) -> list[Row]:
        pages = self.browser.pages()
        here = [p.agent for p in pages]
        return [self._page_row(page) for page in pages] + [
            Row(
                a, "off", a.name, a.site, "Opens when you choose it", "", a.task
            )
            for a in self.team
            if not any(a is one for one in here)
        ]

    def _page_row(self, page: Page) -> Row:
        agent, site = page.agent, self.site_of(page)
        kind, state = page.conversation.state
        if self.setup and self.setup.page is page:
            state = f"Being set up. {state}"
        send = WHO[site.submit] if site else ""
        if site and site.open_in == "copy":
            send = "You, by hand"
        where = page.site_name or "No website"
        return Row(page, kind, agent.name, where, state, send, agent.task)

    def _show_agents_state(self) -> None:
        """Bring the view, the About page and the page windows up to date."""
        if self._closing or not self._chat:
            return
        self.agents.show_rows(self._agent_rows(), self._chat)
        self.agents.page.setEnabled(self.site is not None)
        site = self.site
        self.browser.sender.show_site(site)
        agent, where = self._chat.agent, self._chat.site_name
        self.assistant.about.show_agent(agent, site)
        self.assistant.website.setText(agent.name if agent.kept else where)
        for window in list(self.page_windows.values()):
            window.refresh()

    def choose_agent(self, key: Page | AgentProfile) -> None:
        """Talk to this agent. One that is not open gets its page first."""
        if isinstance(key, AgentProfile):
            key = self._open_agent(key)
        if key:
            self.use_page(key)
        self._show_agents_state()

    def use_page(self, page: Page) -> None:
        """Put an agent in front, and its tab if the browser is shown."""
        if page is not self._chat and not self._closing:
            self._go_to(page)

    def _open_agent(self, agent: AgentProfile) -> Page | None:
        site = self._load(agent.site)
        if not site:
            return None
        if (away := self._away(site.name)) and site.open_in != "copy":
            self._say(
                f"{site.name} has one window, and {away.agent.name} works "
                f"there. Close that chat first.",
                "warn",
            )
            return None
        return self._open(site, agent=agent)

    def attend(self, page: Page) -> None:
        """Go to an agent that waits, and to what it waits for."""
        if page not in self.browser.pages():
            return
        cards = page.conversation.cards
        here = self.tabs.page() is self.agents
        self.use_page(page) if here else self.tabs.choose(page)
        self.assistant.show()
        self.assistant.sections.setCurrentIndex(0)
        if self.editor.diff:
            self.tabs.choose(self.editor.diff)
        elif here and ("send" in cards or page.conversation.hint):
            self.show_page(page)

    # --- changes to an agent --------------------------------------------------

    def set_submit(self, submit: str, name: str = "") -> None:
        """Change who presses send on a website, for all its chats."""
        site = self.known.get(name) if name else self.site
        if not site or site.submit == submit:
            return
        site.submit = submit
        try:
            site.save()
        except OSError as e:
            self._say(f"This could not be saved: {e}", "warn")
        self.backend.set_submit(site.name, submit)
        self._show_agents_state()

    def rename_agent(self, name: str, task: str) -> None:
        """Save the name and task from the About page."""
        page, about = self._chat, self.assistant.about
        if problem := name_problem(name, self._names(page.agent)):
            about.show_problem(problem)
            return
        page.agent.name, page.agent.task = name, task
        try:
            self.keep_agent(page)
        except OSError as e:
            about.show_problem(f"This could not be saved: {e}")
            return
        about.agent = None  # show it as it is now
        self._show_agents_state()

    def keep_agent(self, page: Page) -> None:
        """Keep an agent for the next start. Raises OSError."""
        agent = page.agent
        agent.kept = True
        if not any(one is agent for one in self.team):
            self.team.append(agent)
        self.browser.name_tab(page)
        self.backend.set_role(page.driver, agent.role)
        self._show_agents_state()
        save_team(self.team)

    def remove_agent(self, agent: AgentProfile | None = None) -> None:
        agent = agent or self._chat.agent
        box = QMessageBox(self)
        box.setWindowTitle("Remove agent")
        box.setText(f"Remove {agent.name}?")
        box.setInformativeText(
            "Its name and task are lost. The website and its sign-in stay."
        )
        remove = box.addButton("Remove", QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        remove.clicked.connect(lambda: self._forget_agent(agent))
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.open()

    def _forget_agent(self, agent: AgentProfile) -> None:
        self.team = [one for one in self.team if one is not agent]
        try:
            save_team(self.team)
        except OSError as e:
            self._say(f"This could not be saved: {e}", "warn")
        agent.kept, agent.task = False, ""
        for page in self.browser.pages():
            if page.agent is agent:
                self.backend.set_role(page.driver, "")
                self.browser.name_tab(page)
                self.close_chat(page)
        self._show_agents_state()

    def _agent_menu(self, key: Page | AgentProfile, place: QPoint) -> None:
        menu = QMenu(self)
        menu.aboutToHide.connect(menu.deleteLater)
        agent = key if isinstance(key, AgentProfile) else key.agent
        if agent is key:
            menu.addAction("Open", lambda: self.choose_agent(key))
        else:
            self._page_actions(menu, key)
        if agent.kept:
            menu.addSeparator()
            menu.addAction("Remove agent…", lambda: self.remove_agent(agent))
        menu.popup(place)

    def _page_actions(self, menu: QMenu, page: Page) -> None:
        busy, site = page.conversation.busy, self.site_of(page)
        show = menu.addAction("Show page", lambda: self.show_page(page))
        show.setEnabled(site is not None)
        stop = menu.addAction("Stop", lambda: self.backend.stop(page.driver))
        stop.setEnabled(busy)
        if site and site.open_in != "copy":
            menu.addSeparator()
            for submit, who in WHO.items():
                one = menu.addAction(
                    f"{who} press{'' if who == 'You' else 'es'} send on "
                    f"{site.name}",
                    lambda s=submit: self.set_submit(s, site.name),
                )
                one.setCheckable(True)
                one.setChecked(site.submit == submit)
            menu.addSeparator()
        close = menu.addAction("Close chat", lambda: self.close_chat(page))
        close.setEnabled(not busy)

    # --- pages in windows of their own ----------------------------------------

    def show_page(self, page: Page | None = None, passing=False) -> None:
        """Show the page of an agent in a window, over any view."""
        page = page or self._chat
        if not self.site_of(page):
            return
        self.use_page(page)
        window = self.page_windows.get(page)
        if isinstance(page, AwayTab) and not window:
            self._show_away(page)
            return
        if not window:
            title = f"{page.agent.name}: {page.site_name}"
            window = PageWindow(self, page, title)
            window.passing = passing
            window.show()
            page.setFocus()
        window.raise_()
        window.activateWindow()

    def _show_away(self, page: AwayTab) -> None:
        """Bring up the website's own window, or say how to carry messages."""
        if isinstance(page.driver, WindowDriver):
            self.backend.submit(page.driver.show(), driver=page.driver)
        else:
            self.show_chat()

    def _take_page_back(self, page: Page) -> None:
        if window := self.page_windows.get(page):
            window.reject()

    def page_returned(self) -> None:
        if not self._closing:
            self._show_work()

    # --- setting up -----------------------------------------------------------

    def new_agent(self) -> None:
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
        else:
            agent = AgentProfile(choice.name, site.name, choice.task)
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
