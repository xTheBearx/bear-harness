"""When an agent is told again who it is and who works with it.

A long conversation loses its beginning. Programs such as Claude Code go on
with a summary of it, and websites leave out what is too long ago.
"""

from __future__ import annotations

AGAIN_AFTER = 10  # requests


class AgentBrief:
    """Part of an agent."""

    _since = 0  # requests since it was told all of it, with that one
    _heard = 0  # summaries of its chat that it was told all of it after
    _telling_all = (False, 0)  # the same for the request on its way

    def _brief_again(self) -> bool:
        """Whether the next request has to say all of it. That also counts
        for a new conversation, which knows nothing of an earlier one."""
        again = (
            not self.chat.introduced
            or self._since >= AGAIN_AFTER
            or self.chat.summaries != self._heard
        )
        self._telling_all = (again, self.chat.summaries)
        return again

    def _brief_later(self) -> None:
        """There is no room for it in this request."""
        self._telling_all = (False, self._heard)

    def _briefed(self) -> None:
        """The request has arrived. A summary made since then still counts."""
        again, self._heard = self._telling_all
        self._since = 1 if again else self._since + 1
