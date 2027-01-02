"""Agents whose AI no longer knows what was said before.

No chat outlives the program: a website shows a new one, and what an API was
sent is not saved. Such an agent can be used like any other. With its first
request, from the user or from another agent, it is told who it is, who its
lead is and how to work here.
"""

from __future__ import annotations

from .driver import Driver
from .team import AgentProfile, save_team
from .theme import wrapped

NOTE = "forgot"  # the card in the conversation that says so


def goes_on_note(name: str) -> str:
    return (
        f"{name} can go on with its own conversation from before. It does so "
        "with your next request. If it no longer finds it, it is told again "
        "who it is and how to work here. New chat starts without it."
    )


def forgot_note(name: str) -> str:
    return (
        f"{name} worked here before, but its AI no longer knows that "
        "conversation. Just go on: with the first request it is also told "
        "who it is, what it is for, who its lead is and how to work here."
    )


class MemoryMixin:
    """Mark these agents, and see to it that each is reminded once."""

    def tell_role(self, page) -> None:
        """Let the chat of an agent know what to tell its AI."""
        agent = page.agent
        self.backend.set_role(page.driver, agent.role, agent.reminder)

    def begin_chat(self, page) -> None:
        """An agent got a new chat."""
        agent, talk = page.agent, page.conversation
        agent.begin_again()
        self.tell_seat(agent)
        if agent.role or agent.reminder:
            self.tell_role(page)
        if agent.forgot or agent.remembers:
            words = goes_on_note if agent.remembers else forgot_note
            talk.put_card(NOTE, wrapped(words(agent.name)))

    def forgotten(self, agent: AgentProfile) -> bool:
        """Whether it has to be reminded before it knows its work."""
        here = any(p.agent is agent for p in self.browser.pages())
        if agent.remembers:
            return False
        return agent.forgot if here else agent.used

    def _met(self, driver: Driver) -> None:
        """The first request of a chat has reached the AI."""
        pages = (p for p in self.browser.pages() if p.driver is driver)
        page = next(pages, None)
        if not page or self._closing:
            return
        agent, reminder = page.agent, page.agent.reminder
        new = not agent.used
        agent.used, agent.forgot = True, False
        if reminder:
            page.conversation.put_card(NOTE, None)
            text = f"Reminded {agent.name} who it is and how to work"
            self.assistant.add_did(text, reminder, True, page.conversation)
        self.tell_role(page)
        if new and agent.kept:
            try:
                save_team(self.team)
            except OSError as e:
                self._say(f"This could not be saved: {e}", "warn")
        self._show_agents_state()
