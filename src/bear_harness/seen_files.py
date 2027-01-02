"""Remember which text of each file an agent has seen.

Several agents can work in one project. Replacing a whole file is only safe for
an agent that knows what the file holds now.
"""

from __future__ import annotations

from .tool_catalog import ToolError


def _mark(lines: list[str]) -> int:
    """Tell texts apart without keeping them. Line endings do not count."""
    return hash(tuple(lines))


class SeenFiles:
    """What one agent knows. The agents of a project share the writers."""

    def __init__(self, writers: dict[str, SeenFiles] | None = None) -> None:
        # By file name. None stands for text that was not seen in full.
        self._marks: dict[str, int | None] = {}
        # The agent that changed each file last.
        self._writers = {} if writers is None else writers

    def saw(self, name: str, lines: list[str]) -> None:
        self._marks[name] = _mark(lines)

    def knows(self, name: str, text: str) -> bool:
        """Whether nothing is in the file that would surprise this agent."""
        if name in self._marks:
            return self._marks[name] == _mark(text.splitlines())
        return self._writers.get(name, self) is self

    def check(self, name: str, text: str) -> None:
        """Refuse to replace text that this agent has not seen."""
        if not self.knows(name, text):
            raise ToolError(
                f"{name} was changed by someone else and you have not seen "
                "that. Read it again before you replace it."
            )

    def wrote(self, name: str, before: str | None, after: str) -> None:
        """A changed part says nothing about the rest, so a file with unseen
        text stays one."""
        known = before is None or self.knows(name, before)
        self._writers[name] = self
        self._marks[name] = _mark(after.splitlines()) if known else None
