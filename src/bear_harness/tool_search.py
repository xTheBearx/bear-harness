"""Match project files and present search results with bounded context."""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .tool_catalog import ToolError

SECRET_NAMES = [
    ".env*",
    "*.pem",
    "*.key",
    "*.pfx",
    "*.p12",
    "*.kdbx",
    "id_*",
    ".npmrc",
    ".pypirc",
    ".netrc",
    ".git-credentials",
    "credentials*",
    "secrets*",
]
SECRET_DIRS = {".git", ".ssh", ".aws", ".azure", ".gnupg"}
MAX_HITS = 200


def pick_lines(
    lines: list[str], test: Callable[[str], object], context: int
) -> tuple[str, int]:
    """The lines that pass a test, with their numbers and the lines around
    them."""
    hits = [i for i, line in enumerate(lines) if test(line)]
    out, last, marked = [], -1, set(hits)
    for hit in hits[:MAX_HITS]:
        for i in range(
            max(hit - context, last + 1), min(hit + context + 1, len(lines))
        ):
            if context and out and i > last + 1:
                out.append("--")
            out.append(
                f"{i + 1}{':' if i in marked else '-'} "
                f"{lines[i].rstrip()[:300]}"
            )
            last = i
    return "\n".join(out), len(hits)


def file_filter(patterns: str) -> Callable[[Path], bool]:
    """Match files against patterns such as "*.vhd, rtl/*.v" or
    "**/*.{vhd,xdc}"."""
    while braces := re.search(
        r"([^\s,;{}]*)\{([^{}]*)\}([^\s,;{}]*)", patterns
    ):
        each = ",".join(
            braces[1] + x.strip() + braces[3] for x in braces[2].split(",")
        )
        patterns = patterns[: braces.start()] + each + patterns[braces.end() :]
    wanted = [
        p.replace("\\", "/").removeprefix("./").casefold()
        for p in re.split(r"[\s,;]+", patterns)
        if p
    ]
    wanted += [p.removeprefix("**/") for p in wanted]

    def test(rel: Path) -> bool:
        names = (rel.name.casefold(), rel.as_posix().casefold())
        return not wanted or any(
            fnmatch.fnmatchcase(n, p) for n in names for p in wanted
        )

    return test


def is_secret(rel: Path) -> bool:
    name = rel.name.casefold()
    return any(fnmatch.fnmatchcase(name, p) for p in SECRET_NAMES) or any(
        part.casefold() in SECRET_DIRS for part in rel.parts
    )


@dataclass(frozen=True)
class SearchRequest:
    """File scope and matching rules for a plain or isolated regex search."""

    text: str
    path: str = "."
    files: str = ""
    context: int = 0
    regex: bool = False

    def matcher(self):
        text = self.text
        if self.regex:
            try:
                # In JSON, \\b stands for a backspace, which nobody looks for
                # in source files.
                return re.compile(
                    text.replace("\b", r"\b"), re.IGNORECASE
                ).search
            except re.error as e:
                raise ToolError(
                    f"The pattern is not a valid regular expression: {e}"
                ) from None
        needle = text.casefold()
        return lambda line: needle in line.casefold()


def _contents(project, rel):
    """Silently skip matches in secret, unreadable and non-text files."""
    try:
        real, real_rel = project._resolve(str(rel))
        if is_secret(rel) or is_secret(real_rel):
            return None
        return project._load(real, real_rel).splitlines()
    except (ToolError, OSError):
        return None  # one such file must not end the whole search


def find_matches(project, request: SearchRequest) -> str:
    """Return numbered matches and context for each eligible file."""
    if not request.text:
        raise ToolError("text is empty.")
    full, _ = project._resolve(request.path)
    fits = file_filter(request.files)
    context = min(max(request.context, 0), 10)
    test = request.matcher()
    out, shown, more, others = [], 0, 0, 0
    for file in project._walk(full):
        rel = file.relative_to(project.root)
        if not fits(rel):
            continue
        lines = _contents(project, rel)
        if lines is None:
            continue
        part, count = pick_lines(lines, test, context)
        if count and shown < MAX_HITS:
            out.append(f"{rel.as_posix()}\n{part}")
            shown += min(count, MAX_HITS)
            more += max(count - MAX_HITS, 0)
        elif count:
            more, others = more + count, others + 1
    if more:
        out.append(
            f"... and {more} more matches, {others} more files. Narrow "
            f"the search."
        )
    return "\n\n".join(out) or "No matches."
