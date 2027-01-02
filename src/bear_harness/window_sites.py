"""Open and switch conversations and manage site selection."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from .browser_pane import AwayTab
from .dialogs import AddSite, Settings
from .driver import Driver
from .sites import Site, SiteError, load_site, site_names
from .team import AgentProfile, save_team
from .webview import WebTab


def setup_problem(
    project: Path | None, site: Site | None, report: dict | None
) -> str:
    """Explain the first missing prerequisite for sending a request."""
    if not project:
        return "Choose a project folder first."
    if not site:
        return "Choose a website first."
    if not report:
        return "Waiting for the website."
    if not report["on_site"]:
        host = report["host"]
        problem = (
            f"The browser is on {host or 'an empty page'}. If you are "
            "signing in, carry on there. If this is the chat page, press "
            "Pick for the message box."
        )
        if site.open_in == "app" and host.endswith("microsoftonline.com"):
            problem += (
                ' For a work account, set "Open in" on the browser tab to '
                "Separate Edge window: this window cannot show that the "
                "PC is your company's."
            )
        return problem
    if report["input"] != "found":
        return (
            "The message box was not found. Sign in on the browser tab if "
            "needed, or press Pick there and click the box."
        )
    return ""


class SiteTabsMixin:
    """Keep each open chat connected to its own site and driver."""

    def _fill_sites(self) -> None:
        sites = self.browser.sites
        sites.clear()
        sites.addItems(site_names())
        sites.setCurrentIndex(
            sites.findText(self._chat.site_name) if self._chat else -1
        )

    def _open_first(self) -> None:
        """Open the website used last. If its file is broken, open another
        one."""
        problems, site = [], None
        for name in dict.fromkeys(
            [self.saved.value("site", "duck"), "duck", *site_names()]
        ):
            try:
                site = load_site(name) if name in site_names() else None
            except SiteError as e:
                problems.append(str(e))
            if site:
                break
        self._use_chat(self._open(site))
        for problem in problems:
            self.assistant.add_problem(problem, False)

    def _open(
        self,
        site: Site | None,
        after: QWidget | None = None,
        agent: AgentProfile | None = None,
    ) -> WebTab | AwayTab:
        if site:
            self.known[site.name] = site
        page = self.browser.open(site, self.close_chat, after)
        page.agent = agent or self._new_agent(site)
        page.conversation = self.assistant.open_conversation()
        if page.agent.api:
            page.driver.owner = page.agent
            page.conversation.again = "Go on"
        self._look_back(page)
        self.browser.name_tab(page)
        if page.agent.role:
            self.backend.set_role(page.driver, page.agent.role)
        if self._chat:
            self.assistant.show_conversation(self._chat.conversation)
        return page

    def _use_chat(self, page: WebTab | AwayTab) -> None:
        """Let the assistant work in this chat."""
        if page is self._chat:
            return
        self.editor.close_diff()
        self._chat, self.report = page, {}
        site = self.site
        self.browser.show_page(page, site.open_in if site else "")
        self.assistant.show_conversation(page.conversation)
        if site and not page.agent.api:
            self.saved.setValue("site", site.name)
        self.backend.set_site(site, page.driver)
        self._check()
        self._resume_view()

    def _load(self, name: str) -> Site | None:
        if (known := self.known.get(name)) and known.open_in == "api":
            return known
        try:
            return load_site(name)
        except SiteError as e:
            self.assistant.add_problem(str(e), False)
            return None

    def _away(self, name: str) -> AwayTab | None:
        """The tab of a website outside this window. There is one, as it has one
        window."""
        pages = (
            p
            for p in self.browser.pages()
            if isinstance(p, AwayTab) and p.site_name
        )
        return next((p for p in pages if p.site_name == name), None)

    def _replace(self, old: WebTab | AwayTab, site: Site) -> None:
        """Start a new chat in the place of another."""
        used, front = old is self._chat, old is self.tabs.page()
        self.backend.forget(
            old.driver
        )  # first, as two windows cannot share a profile
        new = self._open(site, after=old, agent=self._moved(old, site))
        if front:
            self.tabs.choose(new)
        elif used:
            self._use_chat(new)
        self._drop(old)

    def _moved(self, old: WebTab | AwayTab, site: Site) -> AgentProfile | None:
        """An agent with a name stays when its chat starts again."""
        agent = old.agent
        if not agent.kept:
            return None
        if agent.site != site.name:
            agent.site = site.name
            save_team(self.team)
        return agent

    def _drop(self, page: WebTab | AwayTab) -> None:
        if window := self.page_windows.get(page):
            window.dismiss()
        self.assistant.close_conversation(page.conversation)
        self.browser.remove(page)
        self._show_agents_state()

    def open_site(self, name: str) -> None:
        """Start a chat with a website in the browser window used last."""
        if self._busy:
            return
        if (away := self._away(name)) and away is not self._chat:
            self._go_to(away)
        elif site := self._load(name):
            self._replace(self._chat, site)
        self._fill_sites()

    def _go_to(self, page: WebTab | AwayTab) -> None:
        """Go to a browser window, or only use it if a code window is in
        front."""
        if self.tabs.page() in self.browser.pages():
            self.tabs.choose(page)
        else:
            self._use_chat(page)

    def _site_chosen(self, index: int) -> None:
        name = self.browser.sites.itemText(index)
        if name != self._chat.site_name:
            self.open_site(name)

    def reopen(self, name: str) -> None:
        """Close all chats with a website and start one afresh."""
        pages = [p for p in self.browser.pages() if p.site_name == name]
        if not pages or not (site := self._load(name)):
            return
        keep = self._chat if self._chat in pages else pages[-1]
        for page in pages:
            if page is not keep:
                self.backend.forget(page.driver)
                self._drop(page)
        self._replace(keep, site)

    def new_chat(self) -> None:
        if not self.site:
            return
        if self.browser.away:
            away = self._chat  # a website has one such window, which is this
            if away.conversation.busy:
                return
            old, away.conversation = (
                away.conversation,
                self.assistant.open_conversation(),
            )
            away.conversation.again = old.again
            self._look_back(away)
            self.assistant.close_conversation(old)
            self._working(True, away.driver)
            self.backend.new_window_tab(away.driver)
        else:
            self._go_to(self._open(self.site))

    def add_browser(self, name: str) -> None:
        """Add a browser window and go to it."""
        self._fill_sites()
        if away := self._away(name):
            self.tabs.choose(away)
            self.new_chat()
        elif site := self._load(name):
            self.tabs.choose(self._open(site))

    def close_chat(self, page: WebTab | AwayTab) -> None:
        if page.conversation.busy:
            return
        rest = [p for p in self.browser.pages() if p is not page]
        if not rest:
            if self.site:  # the assistant always has a chat
                self._replace(page, self.site)
            return
        after = self.tabs.latest(rest)
        self.backend.forget(page.driver)
        if page is self.tabs.page():
            self.tabs.choose(after)
        elif page is self._chat:
            self._use_chat(after)
        self._drop(page)

    def add_site(self) -> None:
        dialog = AddSite(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.accepted.connect(lambda: self.add_browser(dialog.site.name))
        dialog.open()

    def open_settings(self) -> None:
        if not (site := self.site):
            return
        dialog = Settings(self, site, load_async=True)

        def applied():
            if not dialog.site_changed and not dialog.tools_changed:
                return
            old = self.known.get(site.name, site)
            self.known[site.name] = dialog.site
            if dialog.site.url != old.url:
                self.reopen(site.name)
            else:
                self.backend.update_site(dialog.site)
            if dialog.tools_changed:
                self.backend.reload_servers()

        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.applied.connect(applied)
        dialog.open()

    def _move_site(self) -> None:
        place, site = self.browser.place.currentData(), self.site
        if site and place != site.open_in:
            site.open_in = place
            site.save()
            self.reopen(site.name)

    def _retry(self) -> None:
        if not self.site:
            return
        if self.browser.web:
            self.browser.retry_card(self.site)
            page, self._chat = self._chat, None
            self._use_chat(page)
        else:
            self.reopen(self.site.name)

    def _site_found(self, site: Site) -> None:
        if old := self.known.get(site.name):
            # The chat may not have heard yet who presses send now.
            site.submit = old.submit
            self.known[site.name] = site
            site.save()

    def _surveyed(self, driver: Driver, report: dict) -> None:
        if not self._chat or driver is not self._chat.driver:
            return  # it was on its way while the user went to another tab
        if report.get("closed"):
            self.report = {}
        elif not report.get("loading"):
            self.report = report
            self.browser.show_report(report)
        if self.setup and self.setup.page is self._chat:
            self.setup.show_report(report)
        self._check()

    def _check(self) -> None:
        """Say what is still needed before a request can be sent."""
        problem = setup_problem(self.project, self.site, self.report)
        self.assistant.set_problem(problem)
        self.commands.refresh()
        if not self._busy and not self._picking:
            self._say(
                "Setup needed" if problem else "Ready",
                "warn" if problem else "ok",
            )

    # --- picking ------------------------------------------------------------

    def _pick(self, part: str) -> None:
        if self._picking:
            self.backend.cancel_pick()
        else:
            self.backend.pick(part)

    def _picking_changed(self, part: str) -> None:
        self._picking = part
        self.browser.show_picking(part)
        if self.setup:
            self.setup.show_picking(part)
        if part:
            what = {
                "input": "message box",
                "send": "send button",
                "reply": "latest reply",
            }[part]
            self._say(
                f"Click the {what} on the page. The click is caught, so "
                f"nothing is sent"
            )
        else:
            self._check()
