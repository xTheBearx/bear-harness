"""The Agents menu."""

from __future__ import annotations


class AgentCommands:
    """Commands about the agent in front, whatever view is shown."""

    def _agents_menu(self):
        window = self.host
        self.current = self.addMenu("Age&nts")
        self.add(
            "new-agent",
            "New website agent…",
            "Ctrl+Shift+N",
            window.new_agent,
        )
        self.add(
            "new-api-agent",
            "New API agent…",
            "Ctrl+Shift+A",
            lambda: window.new_api_agent(),
        )
        self.add("agent-page", "Show page", "", lambda: window.show_page())
        self.add("agent-api", "Change model or key…", "", window.change_api)
        self.add(
            "agent-messages",
            "Messages between agents",
            "",
            window.show_messages,
        )
        self.add("agent-decisions", "Decisions", "", window.show_decisions)
        self.add("agent-arrange", "Arrange agents…", "", window.arrange_agents)
        self.add("agent-rules", "Rules for all agents…", "", window.show_rules)
        self.add("agent-close", "Close chat", "", self._close_chat)
        self.add("agent-remove", "Remove agent…", "", window.remove_agent)

    def _close_chat(self):
        self.host.close_chat(self.host._chat)

    def _agent_state(self, w, actions):
        agent = w._chat and w._chat.agent
        api = bool(agent and agent.api)
        actions["agent-page"].setEnabled(w.site is not None and not api)
        actions["agent-api"].setEnabled(api and not w._busy)
        actions["agent-close"].setEnabled(not w._busy)
        actions["agent-remove"].setEnabled(bool(agent and agent.kept))
