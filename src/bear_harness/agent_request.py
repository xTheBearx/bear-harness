"""Build the tool catalogue and resolve files for the next message."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass

from .attach import Part, mentioned
from .protocol import ROLE_OVER
from .tools import Tool, ToolError, is_secret, numbered


def shares(sizes: list[int], room: int) -> list[int]:
    """Divide the room so that long items get what short ones leave over."""
    out, left = [0] * len(sizes), max(room, 0)
    for rank, i in enumerate(sorted(range(len(sizes)), key=sizes.__getitem__)):
        out[i] = min(sizes[i], left // (len(sizes) - rank))
        left -= out[i]
    return out


def shorten(text: str, limit: int, kept: int = 0) -> str:
    """Cut a long result, preserving its end when it can be read again."""
    over = len(text) - limit
    if over <= 0:
        return text
    if not kept:
        return (
            f"{text[:limit]}\n[cut: {over} more characters. Ask for a smaller "
            f"part.]"
        )
    tail = limit * 2 // 3
    head, cut = text[: limit - tail], text[limit - tail : len(text) - tail]
    first = head.count("\n") + 1
    bad = [
        str(n)
        for n, line in enumerate(cut.split("\n"), first)
        if re.search(r"\b(error|fatal|failed)\b", line, re.IGNORECASE)
    ]
    note = f"cut: lines {first}-{first + cut.count(chr(10))}"
    if bad:
        note += (
            f", with errors in line "
            f"{', '.join(bad[:5])}{'...' if len(bad) > 5 else ''}"
        )
    return (
        f"{head}\n[{note}. To see them, use the tool read_output with "
        f'{{"id": {kept}, "start": {bad[0] if bad else first}, "count": '
        f"60}}, or search them with "
        f'{{"id": {kept}, "text": "error"}}]\n{text[len(text) - tail :]}'
    )


@dataclass(frozen=True)
class _Attachment:
    """A resolved file selection, before applying the message budget."""

    name: str
    first: int
    lines: list[str]
    whole: list[str]  # all lines of the file
    requested: bool
    text: str


class RequestBuilder:
    """Collect the instructions and attachments that fit in a message."""

    def _mcp_lines(self) -> list[str]:
        lines = []
        for name, (_, tool) in self.mcp.tools.items():
            summary = " ".join((tool.description or "").split())[:120]
            lines.append(f"- {name}: {summary}")
        return lines

    async def _list_mcp(self) -> str:
        return "\n".join(self._mcp_lines())

    def _tool_list(self, limit: int) -> str:
        lines = [self._tool_line(t) for t in self.tools.values() if t.listed]
        used, hidden = sum(map(len, lines)), 0
        for line in self._mcp_lines():
            used += len(line) + 1
            if used > limit:
                hidden += 1
            else:
                lines.append(line)
        if hidden:
            lines.append(
                f"- {hidden} more MCP tools; call list_mcp_tools to see them."
            )
        return "\n".join(lines)

    @staticmethod
    def _tool_line(t: Tool) -> str:
        params = "; ".join(
            f"{p.rstrip('?')} ({'optional, ' if p.endswith('?') else ''}{d})"
            for p, d in t.params.items()
        )
        return f"- {t.name}: {t.description} Arguments: {params or 'none'}"

    async def _attachments(
        self, request: str, parts: list[Part]
    ) -> list[_Attachment]:
        """Read requested files and eligible mentions in priority order."""
        asked, named = mentioned(
            request, await asyncio.to_thread(self.files.names)
        )
        chosen = [(p, True) for p in parts] + [
            (Part(self.files.root / n), True) for n in asked
        ]
        chosen += [(Part(self.files.root / n), False) for n in named]
        items, whole = [], set()
        for part, wanted in chosen:
            item = await self._selection(part, wanted, whole)
            if item is not None:
                items.append(item)
        return items

    async def _selection(self, part: Part, wanted: bool, whole: set):
        path = self._here(part.path.resolve())
        if path in whole:
            return None
        inside = path.is_relative_to(self.files.root)
        if not wanted and (
            not inside or is_secret(path.relative_to(self.files.root))
        ):
            return None
        try:
            name, lines = await self.files.content(str(path))
        except (ToolError, OSError) as e:
            if wanted:
                raise ToolError(f"Nothing was sent. {e}") from e
            return None
        if not part.start:
            whole.add(path)
        first, some = part.find_in(lines)
        text = "\n".join(some)
        if not wanted and self.chat.shown.get(name) == text:
            return None
        return _Attachment(name, first, some, lines, wanted, text)

    async def _attached(
        self, request: str, parts: list[Part], room: int
    ) -> str:
        """Fit whole lines into the request and record complete files."""
        self._showing = {}
        items = await self._attachments(request, parts)
        # Reserve room for each file heading and truncation notice.
        room -= 100 * len(items)
        sizes = [len(item.text) for item in items]
        out = []
        for item, share in zip(items, shares(sizes, room), strict=True):
            out.extend(self._render(item, share))
        return "\n\n".join(out)

    def _render(self, item: _Attachment, share: int) -> list[str]:
        out = []
        name, first, some = item.name, item.first, item.lines
        total, text = len(item.whole), item.text
        if len(text) > share:
            if not item.requested:
                return []  # The AI can read the part it needs.
            kept = text[: share + 1].rpartition("\n")[0]
            some = kept.split("\n") if kept else []
        if some or not total:
            out.append(numbered(name, first, some, total))
            self.files.seen.saw(name, item.whole)
            last = first + len(some) - 1
            part = (
                ""
                if len(some) == total
                else f", lines {first}-{last} of {total}"
            )
            self.ui.activity(f"Attached {name}{part}", f"{len(some)} lines")
        if len(text) > share:
            out.append(
                f"The rest of {name} did not fit. Read what you need of it."
            )
        elif len(some) == total:
            self._showing[name] = text
        return out

    def _role_note(self, again: bool) -> list[str]:
        """What the AI is for, if that changed since it was last told. One
        that worked before is reminded in the first request of a new chat."""
        if self.reminder and not self.chat.introduced:
            return [self.reminder]
        if self.role == self._told_role and not (again and self.role):
            return []
        return [self.role or ROLE_OVER]

    def _notes(self, again: bool) -> list[str]:
        """What changed since the last request: the AI's role, and its edits
        that the user undid. With ``again`` it is told all that still counts,
        as it may not remember it."""
        news = [c for c in self.chat.switched if c.undone != c.told]
        undone = ", ".join(c.name for c in news if c.undone)
        back = ", ".join(c.name for c in news if not c.undone)
        out = self._role_note(again) + self._team_note(again)
        out += self._copy_note(again)
        if undone:
            out.append(
                f"Note: I undid your changes to {undone}, so they are as "
                f"they were before."
            )
        if back:
            out.append(f"Note: I put your changes to {back} back.")
        return out
