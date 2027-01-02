"""The Agents menu."""

from __future__ import annotations

from .ui import AT_WORK


class AgentCommands:
    """Commands about the agent in front, whatever view is shown."""

    def _agents_menu(self):
        window = self.host
        self.current = self.addMenu("Age&nts")
        for name, text, keys, action in (
            (
                "new-agent",
                "New website agent…",
                "Ctrl+Shift+N",
                window.new_agent,
            ),
            (
                "new-api-agent",
                "New API agent…",
                "Ctrl+Shift+A",
                lambda: window.new_api_agent(),
            ),
            (
                "new-outside-agent",
                "New outside agent…",
                "",
                lambda: window.new_outside_agent(),
            ),
            *self._about_one(window),
            *self._about_all(window),
            ("agent-close", "Close chat", "", self._close_chat),
            ("agent-remove", "Remove agent…", "", window.remove_agent),
        ):
            self.add(name, text, keys, action)

    @staticmethod
    def _about_all(window) -> tuple:
        return (
            (
                "agent-messages",
                "Messages between agents",
                "",
                window.show_messages,
            ),
            ("agent-decisions", "Decisions", "", window.show_decisions),
            ("agent-rooms", "Rooms and tasks", "", window.show_rooms),
            ("agent-schedules", "Schedules", "", window.show_schedules),
            (
                "agent-schedule",
                "New schedule…",
                "",
                lambda: window.new_schedule(),
            ),
            ("agent-ask", "Ask several agents…", "", window.ask_several),
            ("agent-copies", "Project copies…", "", window.show_copies),
            ("agent-arrange", "Arrange agents…", "", window.arrange_agents),
            ("agent-rules", "Rules for all agents…", "", window.show_rules),
        )

    @staticmethod
    def _about_one(window) -> tuple:
        def settings():
            window.show_settings(window._chat.agent)

        def hand_over():
            window.hand_over(window._chat.agent.name)

        return (
            ("agent-settings", "Agent settings…", "", settings),
            ("agent-hand", "Hand over its work…", "", hand_over),
            ("agent-page", "Show page", "", lambda: window.show_page()),
            (
                "agent-api",
                "Change model or key…",
                "",
                lambda: window.change_api(),
            ),
        )

    def _close_chat(self):
        self.host.close_chat(self.host._chat)

    def _agent_state(self, w):
        agent = w._chat and w._chat.agent
        named, site = bool(agent), w.site
        nobody = "Choose an agent first."
        page = site is not None and not site.pageless
        api = named and bool(agent.api)
        for key, able, why in (
            ("agent-settings", named, nobody),
            ("agent-hand", named and bool(site), nobody),
            ("agent-page", page, "This agent has no page." if site else nobody),
            (
                "agent-api",
                api and not w._busy,
                AT_WORK if api else "This is not an API agent.",
            ),
            ("agent-close", not w._busy, AT_WORK),
            (
                "agent-schedule",
                all((w.project, w.team)),
                "Open a project and save an agent first.",
            ),
            (
                "agent-remove",
                named and agent.kept,
                "It is not saved, so there is nothing to remove.",
            ),
        ):
            self.can(key, bool(able), why)
