"""Let an agent work in its own copy, and look into those of others."""

from __future__ import annotations

import asyncio
from pathlib import Path

from .copy_look import CopyLook
from .project_copy import ProjectCopy
from .seen_files import SeenFiles
from .tool_catalog import ToolError
from .tools import ProjectTools

OWN = """\
You work in your own copy of this project. Your edits and commands change only \
that copy, and nothing of it is in the project until I bring it in. So say \
that you changed your copy, never that the project is changed. Stay inside the \
copy with commands. Changes of the project come into your copy by themselves \
at the start of a request."""
SHARED = """\
You work in the project folder itself now, not in a copy of your own. What is \
in your copy stays there until I bring it in, so read files again before you \
change them."""
OTHERS = """\
These agents work in copies of their own: {names}. What they change there is \
not in your files. Look at it with these tools before you say anything of it:
{tools}"""
OUTSIDE = "This works on the project itself, not on the copy of this agent.\n\n"
FEW = 8  # names that are listed


def listed(names: list[str]) -> str:
    more = len(names) - FEW
    shown = ", ".join(names[:FEW])
    return f"{shown} and {more} more" if more > 0 else shown


class AgentCopy(CopyLook):
    """Part of an agent."""

    copy: ProjectCopy | None = None  # None for the project folder itself
    _told_copy = ""  # what it was told of the copies
    _telling_copy = ("", 0)  # the same, on its way, with how much news

    @property
    def outside_note(self) -> str:
        """Said of tools from outside, which know nothing of copies."""
        return OUTSIDE if self.copy else ""

    def sit(self, copy: ProjectCopy | None) -> None:
        """Work there from now on."""
        if copy is not self.copy:
            self.copy = copy
            root = copy.root if copy else self.project
            seen = SeenFiles() if copy else self._shared
            self._work_on(ProjectTools(root, self.ui, seen))
        if copy:
            self.files.where = f" in the copy of {copy.about.agent}"

    async def catch_up(self) -> None:
        """Take over what changed in the project since the last request."""
        if not self.copy:
            return
        try:
            news = await asyncio.to_thread(self.copy.update)
        except (ToolError, OSError) as e:
            self.ui.activity("Bring its copy up to date", str(e), ok=False)
            return
        if news.names:
            names = listed(news.names)
            self.copy.news.append(
                f"These files changed in the project, and now in your copy "
                f"too: {names}. Read them again before you change them."
            )
            self.ui.activity(f"Brought its copy up to date: {names}", names)
        if news.clashes:
            self.ui.activity(
                "Changed here and in the project, so you decide when you "
                f"bring it in: {listed(news.clashes)}",
                "\n".join(news.clashes),
            )

    def _here(self, path: Path) -> Path:
        """A file of the project, as it is in the copy."""
        project = self.project.resolve()
        if not self.copy or not path.is_relative_to(project):
            return path
        return self.files.root / path.relative_to(project)

    # --- what it is told ------------------------------------------------------

    def _copy_note(self, again: bool) -> list[str]:
        """Where it works and who works elsewhere, told again when that
        changes, and what became of its copy."""
        text = "\n\n".join(filter(None, (self._own_note(), self._seen_note())))
        news = self.copy.news if self.copy else []
        self._telling_copy = (text, len(news))
        new = again or text != self._told_copy
        out = [text] if text and new else []
        if OWN in self._told_copy and not self.copy:
            out.insert(0, SHARED)
        return out + [f"Note: {one}" for one in news]

    def _own_note(self) -> str:
        return OWN if self.copy else ""

    def _seen_note(self) -> str:
        """Who has a copy to look at, and how."""
        box = self.mailbox
        others = [m.name for m in box.others() if m.copy] if box else []
        if not others:
            return ""
        looks = self._looking()
        self.tools |= {t.name: t for t in looks}
        tools = "\n".join(map(self._tool_line, looks))
        return OTHERS.format(names=", ".join(others), tools=tools)

    def _knows_copy(self) -> None:
        """What was put together last has reached the AI."""
        self._told_copy, count = self._telling_copy
        self._telling_copy = (self._told_copy, 0)
        if self.copy:
            del self.copy.news[:count]
