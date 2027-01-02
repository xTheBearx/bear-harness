"""The agents: who they are, their view and the windows of their pages."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QMenu, QMessageBox

from .agent_settings import AgentSettings
from .agent_setup import SetupWindow
from .agent_table import Row
from .browser_pane import AwayTab
from .driver import WindowDriver
from .frames import Notice
from .page_window import PageWindow
from .roles import listed
from .send_switch import WHO
from .sites import Site, SiteError
from .spending import spending
from .team import (
    AgentProfile,
    forget_name,
    free_name,
    load_team,
    save_team,
)
from .theme import allow
from .ui import AT_WORK
from .webview import WebTab
from .window_api import cost_today

Page = WebTab | AwayTab
STAYS = (
    " Its copy of the project stays too, until you throw it away under Copies."
)


def _stays(agent: AgentProfile) -> str:
    """What is still there once an agent is removed."""
    if agent.api:
        return "Its key stays in the key store."
    if agent.outside:
        return f"{agent.outside.title} itself and its sign-in stay."
    return "The website and its sign-in stay."


class AgentsMixin:
    """Every open chat is an agent. Those with a name are kept."""

    def _load_team(self) -> None:
        self.page_windows: dict[Page, PageWindow] = {}
        self.settings_windows: list[AgentSettings] = []
        self.setup: SetupWindow | None = None
        self._start_api()
        self._start_outside()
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
        pages, today = self.browser.pages(), spending().agents
        here = [p.agent for p in pages]
        rows = [self._page_row(page, today) for page in pages] + [
            self._away_row(a, today)
            for a in self.team
            if not any(a is one for one in here)
        ]
        return self._under_leads(rows)

    def _away_row(self, a: AgentProfile, today: dict) -> Row:
        kind, state = "off", "Opens when you choose it"
        if count := len(self._waiting_for(a.name, "waits", "held", "unknown")):
            kind, state = (
                "waits",
                (
                    f"{count} messages wait. Open it"
                    if count > 1
                    else "1 message waits. Open it"
                ),
            )
        cost, gone = cost_today(a, today), self.forgotten(a)
        cells = (a.name, a.site, state, "", cost, listed(a.duty, a.task))
        return Row(a, kind, *cells, forgot=gone, news=self.copy_news(a))

    def _page_row(self, page: Page, today: dict) -> Row:
        agent, site = page.agent, self.site_of(page)
        kind, state = page.conversation.state
        if kind == "idle" and (name := self._awaited(agent.name)):
            kind, state = "busy", f"Waits for {name}"
        setup = self.setup
        if setup and setup.page is page and not setup.saved:
            state = f"Being set up. {state}"
        send = WHO[site.submit] if site else ""
        if site and site.open_in == "copy":
            send = "You, by hand"
        where = page.site_name or "No website"
        cost = cost_today(agent, today)
        gone = self.forgotten(agent)
        task = listed(agent.duty, agent.task)
        return Row(
            *(page, kind, agent.name, where, state, send, cost, task),
            forgot=gone,
            news=self.copy_news(agent),
        )

    def _show_agents_state(self) -> None:
        """Bring the view, the About page and the page windows up to date."""
        if self._closing or not self._chat:
            return
        self._tell_team()
        self.agents.show_rows(self._agent_rows(), self._chat)
        site = self.site
        self.agents.show_page_button(site)
        self.browser.sender.show_site(site)
        agent, where = self._chat.agent, self._chat.site_name
        self._show_leads()
        self._show_settings()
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
        try:
            site = agent.open_site()
        except SiteError as e:
            self.assistant.add_problem(str(e), False)
            return None
        if site.pageless:
            return self._open(site, agent=agent)
        if (away := self._away(site.name)) and site.open_in != "copy":
            self._say(
                f"{site.name} has one window, and {away.agent.name} works "
                f"there. Close that chat first.",
                "warn",
            )
            return None
        return self._open(site, agent=agent)

    def attend(self, page: Page | AgentProfile) -> None:
        """Go to an agent that waits, and to what it waits for."""
        if isinstance(page, AgentProfile):
            self.choose_agent(page)
            return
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
        site = (self.known.get(name) or self._load(name)) if name else self.site
        if not site or site.submit == submit or site.pageless:
            return
        site.submit = submit
        try:
            site.save()
        except OSError as e:
            self._say(f"This could not be saved: {e}", "warn")
        self.backend.set_submit(site.name, submit)
        self._show_agents_state()

    def keep_agent(self, page: Page) -> None:
        """Keep an agent for the next start. Raises OSError."""
        agent = page.agent
        agent.kept = True
        if not any(one is agent for one in self.team):
            self.team.append(agent)
        self.browser.name_tab(page)
        self.tell_role(page)
        self._show_agents_state()
        save_team(self.team)

    def remove_agent(self, agent: AgentProfile | None = None) -> None:
        agent = agent or self._chat.agent
        box = Notice(self, "Remove agent", f"Remove {agent.name}?")
        box.setInformativeText(
            "Its name, its task and what was saved of its conversations and "
            "messages are lost. "
            + _stays(agent)
            + (STAYS if agent.copy_id in self.copies else "")
        )
        remove = box.addButton("Remove", QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        remove.clicked.connect(lambda: self._forget_agent(agent))
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.open()

    def _forget_agent(self, agent: AgentProfile) -> None:
        self.team = [one for one in self.team if one is not agent]
        forget_name(self.team, agent.name)
        try:
            save_team(self.team)
        except OSError as e:
            self._say(f"This could not be saved: {e}", "warn")
        self.backend.post.ask(self.backend.post.forget, agent.name)
        self.schedules.forget(agent.name)
        agent.kept, agent.task, agent.duty = False, "", ""
        agent.lead = agent.standin = ""
        for page in self.browser.pages():
            if page.agent is agent:
                self.tell_role(page)
                self.browser.name_tab(page)
                self.close_chat(page)
        self._show_agents_state()

    def _agent_menu(self, key: Page | AgentProfile, place: QPoint) -> None:
        menu = QMenu(self, toolTipsVisible=True)
        menu.aboutToHide.connect(menu.deleteLater)
        agent = key if isinstance(key, AgentProfile) else key.agent
        if agent is key:
            menu.addAction("Open", lambda: self.choose_agent(key))
        else:
            self._page_actions(menu, key)
        menu.addSeparator()
        menu.addAction("Settings…", lambda: self.show_settings(agent))
        self.add_leads(menu, agent.name)
        if agent.site or agent.pageless:
            menu.addAction(
                "Hand over its work…", lambda: self.hand_over(agent.name)
            )
        if agent in self.team:
            menu.addAction(
                "New schedule…", lambda: self.new_schedule(agent.name)
            )
        if agent.copy_id in self.copies:
            menu.addAction(
                "Changes in its copy…", lambda: self.show_copies(agent)
            )
        if agent.kept:
            menu.addAction("Remove agent…", lambda: self.remove_agent(agent))
        menu.popup(place)

    def _page_actions(self, menu: QMenu, page: Page) -> None:
        busy, site = page.conversation.busy, self.site_of(page)
        show = menu.addAction("Show page", lambda: self.show_page(page))
        show.setVisible(not page.agent.pageless)
        allow(show, site is not None, "Choose a website for it first.")
        stop = menu.addAction("Stop", lambda: self.backend.stop(page.driver))
        allow(stop, busy, "No request is running.")
        if site and not site.pageless and site.open_in != "copy":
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
        allow(close, not busy, AT_WORK)

    # --- pages in windows of their own ----------------------------------------

    def show_page(self, page: Page | None = None, passing=False) -> None:
        """Show the page of an agent in a window, over any view."""
        page = page or self._chat
        if not self.site_of(page) or page.agent.pageless:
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
