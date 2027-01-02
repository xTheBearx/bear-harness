"""Messages between agents, as the window shows and steers them."""

from __future__ import annotations

import time

from .driver import Driver
from .mail_book import Member
from .mail_store import NOTE, Message
from .message_card import Earlier, HeldCard, MessageCard
from .roles import known_for
from .rules import Rules, load_rules, save_rules
from .rules_window import RulesWindow
from .spending import set_limit, spending


class MailMixin:
    """Keep the cards and the list of messages up to date."""

    def _start_mail(self) -> None:
        self.mail: dict[int, Message] = {}
        self._members: list[Member] = []
        self.rules, problem = load_rules()
        if problem:
            self._start_problems.append(problem)
        post, view = self.backend.post, self.agents.messages
        post.posted.connect(self._posted)
        post.loaded.connect(self._mail_loaded)
        post.due.connect(self._deliver)
        post.met.connect(self._met)
        post.earlier.connect(self._show_earlier)
        view.let_go.connect(self.let_go)
        view.withdrawn.connect(self.withdraw)
        view.show_saving(self.rules.save)
        self.agents.rules.clicked.connect(self.show_rules)
        self._start_leads()
        self._start_team()
        self._start_copies()
        self._start_schedules()
        self._start_picks()

    def show_messages(self) -> None:
        self.show_agents()
        self.agents.sections.setCurrentIndex(1)

    # --- who is there ---------------------------------------------------------

    def _tell_team(self) -> None:
        """Let the agents know each other. One being set up comes later."""
        unready = self.setup.page if self.setup else None
        members = [
            Member(
                p.agent.name,
                known_for(p.agent.duty, p.agent.task),
                p.site_name,
                p.driver,
                p.agent.place,
                p.agent.seat,
            )
            for p in self.browser.pages()
            if p.site_name and p is not unready
        ]
        open_ones = {m.name for m in members}
        members += [
            Member(
                *(a.name, known_for(a.duty, a.task), a.site, None, a.place),
                a.seat,
            )
            for a in self.team
            if a.name not in open_ones
        ]
        if members != self._members:
            self._members = members
            self.backend.post.ask(self.backend.post.set_team, members)

    def _look_back(self, page) -> None:
        """Offer what was said with this agent before its chat started."""
        post = self.backend.post
        if page.site_name:
            post.ask(post.look_back, page.driver, page.agent.name, time.time())

    def _show_earlier(self, driver: Driver, lines: list) -> None:
        if talk := self._talk(driver):
            talk.lines.insertWidget(0, Earlier(lines))

    # --- messages -------------------------------------------------------------

    def _mail_loaded(self, messages: list[Message]) -> None:
        self.mail = {m.id: m for m in messages}
        self._show_schedules()
        self._show_mail()

    def _posted(self, message: Message) -> None:
        if self._closing:
            return
        self.mail[message.id] = message
        self.schedules.heard(message)
        asks = message.kind == "request"
        for page in self.browser.pages():
            name, talk = page.agent.name, page.conversation
            # The receiver sees it once it gets there.
            came = message.state not in ("waits", "held", "withdrawn")
            came = came or message.kind == NOTE or message.id in talk.mail
            sent = name == message.sender and message.id not in talk.answers
            sent = sent and not asks  # a card of its own shows that
            if sent or (name == message.receiver and came):
                self._show_card(talk, message)
        self._show_mail()

    def _show_card(self, talk, message: Message) -> None:
        if card := talk.mail.get(message.id):
            card.show_state(message)
        elif message.kind == "answer" and message.text == talk.said:
            # The one who answers said it just now. Once is enough.
            talk.answers.add(message.id)
            to = f"Sent to {message.receiver} as the answer"
            to = to if message.receiver else "This answers your question"
            self.assistant.add_did(to, message.text, True, talk)
        else:
            card = talk.mail[message.id] = MessageCard(message)
            talk.add(card)

    def _show_mail(self) -> None:
        self.agents.messages.show_mail(self.mail)
        self._show_team_mail()
        for page in self.browser.pages():
            self._show_held(page)
        self._show_work()

    def _waiting_for(self, name: str, *states: str) -> list[Message]:
        return [
            m
            for m in self.mail.values()
            if m.receiver == name and m.state in states and m.kind != NOTE
        ]

    def _awaited(self, name: str) -> str:
        """The agent whose answer this one waits for, if there is one."""
        asked = [
            m.receiver
            for m in self.mail.values()
            if m.sender == name and m.kind == "question" and m.open
        ]
        return ", ".join(dict.fromkeys(asked))

    def _show_held(self, page) -> None:
        for state in ("held", "unknown"):
            self._show_question(page, state)

    def _show_question(self, page, state: str) -> None:
        """Ask the user about the messages for an agent in this state."""
        held = self._waiting_for(page.agent.name, state)
        talk = page.conversation
        old = talk.cards.get(state)
        if (old.messages if old else []) == held:
            return
        card = None
        if held:
            card = HeldCard(held)
            card.let_go.connect(self.let_go)
            card.withdrawn.connect(self.withdraw)
            card.wanted.connect(self.show_messages)
        talk.put_card(state, card)

    def _deliver(self, driver: Driver) -> None:
        """An agent has messages to get. They wait while the user needs the
        files or writes to this agent."""
        talk = self._talk(driver)
        if self._closing or not talk or talk.busy:
            return
        if self.git.writing or self.git.conflict.dirty():
            return
        ask = self.assistant.ask
        if self._in_front(driver) and ask.hasFocus() and ask.toPlainText():
            return
        self._working(True, driver)
        self.backend.post.deliver(driver)

    def let_go(self, numbers: list[int]) -> None:
        self.backend.post.ask(self.backend.post.let_go, numbers)

    def withdraw(self, numbers: list[int]) -> None:
        self.backend.post.ask(self.backend.post.withdraw, numbers)

    # --- rules ----------------------------------------------------------------

    def show_rules(self) -> None:
        window = RulesWindow(self, self.rules, spending().limit)
        window.finished.connect(window.deleteLater)
        window.open()

    def set_rules(self, rules: Rules, dollars: float) -> None:
        """Raises OSError."""
        save_rules(rules)
        self.rules = rules
        self.backend.post.ask(self.backend.post.set_rules, rules)
        self.agents.messages.show_saving(rules.save)
        if dollars != spending().limit:
            set_limit(dollars)
        self._show_agents_state()
