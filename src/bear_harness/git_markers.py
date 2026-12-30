"""Parse Git conflicts and map blocks to their original source lines."""

from __future__ import annotations

import re
from dataclasses import dataclass

# Accept merge, diff3 and zdiff3 styles with custom marker lengths.
_MARKER = re.compile(r"(<{7,}|\|{7,}|={7,}|>{7,})(?:[ \t].*)?$")


@dataclass(frozen=True)
class Hunk:
    first: int
    last: int
    ours: str
    theirs: str
    base: str | None

    def replacement(self, choice, versions, at_end):
        """Take the chosen sides while preserving missing final newlines."""
        replacement = (
            self.ours + self.theirs
            if choice == "both"
            else getattr(self, choice)
        )
        if not (replacement and at_end):
            return replacement
        last = choice
        if choice == "both":
            last = "theirs" if self.theirs else "ours"
        source = versions[last]
        fragment = getattr(self, last)
        # Git puts its closing marker on a new line even if that side had no
        # trailing newline. Restore the exact ending of the chosen version.
        if not source.endswith("\n") and source.endswith(fragment[:-1]):
            return replacement[:-1]
        return replacement


def _hunk(lines, parts) -> Hunk:
    first, *base, divider, last = (n for n, _ in parts)

    def between(start, end):
        return "".join(line + "\n" for line in lines[start + 1 : end])

    return Hunk(
        first,
        last,
        between(first, base[0] if base else divider),
        between(divider, last),
        between(base[0], divider) if base else None,
    )


def parse(text: str) -> tuple[list[Hunk], list[int]]:
    """Replace complete blocks only. Stray markers prevent staging."""
    lines = text.split("\n")
    markers = []
    hunks = []
    parts = []
    for i, line in enumerate(lines):
        if not (match := _MARKER.fullmatch(line)):
            continue
        markers.append(i)
        token = match[1]
        if token[0] == "<":
            parts = [(i, token)]
        elif parts and len(token) == len(parts[0][1]):
            parts.append((i, token))
        else:
            parts = []
        if token[0] != ">" or not parts:
            continue
        if "".join(s[0] for _, s in parts) in ("<=>", "<|=>"):
            hunks.append(_hunk(lines, parts))
        parts = []
    return hunks, markers


def expected_row(hunks: list[Hunk], index: int, key: str) -> int:
    """Discount all markers and omitted sides before this conflict."""
    expected = hunks[index].first
    for hunk in hunks[:index]:
        fragment = getattr(hunk, key)
        length = (fragment if fragment is not None else hunk.ours).count("\n")
        expected -= hunk.last + 1 - hunk.first - length
    return expected


def source_rows(source, fragment, first):
    """Prefer the expected match when a source fragment occurs twice."""
    if not fragment:
        return first, []
    count = fragment.count("\n")
    if source.split("\n")[first : first + count] != fragment[:-1].split("\n"):
        offset = ("\n" + source + "\n").find("\n" + fragment)
        if offset < 0:
            return first, []
        first = source.count("\n", 0, offset)
    return first, range(first, first + count)
