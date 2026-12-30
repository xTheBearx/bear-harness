"""Group compiler diagnostics and summarize errors in affected files."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Problem:
    file: str
    line: int
    column: int
    error: bool  # not a warning
    text: str


@dataclass
class Look:
    """What a compilation of some files found."""

    files: list[str]  # those asked for and those that use them
    problems: list[Problem]


_NO_LIBRARY = re.compile(r"library (\w+) is not found")
_NO_MODULE = re.compile(
    r"(\S+) is not a module, an interface or a program that the files declare"
)
_FOLLOWS = re.compile(
    r"is not declared|is not a library or a package|is not a package of"
)


def unclear(
    problems: list[Problem],
) -> tuple[list[Problem], list[Problem], list[str]]:
    """Separate clear problems from possible missing-library errors.

    Return both groups and the missing names."""

    libraries = defaultdict(set)
    for p in problems:
        if found := _NO_LIBRARY.fullmatch(p.text):
            libraries[p.file].add(found[1])
    plain, doubt, missing = [], [], set()
    for p in problems:
        if module := _NO_MODULE.fullmatch(p.text):
            missing.add(f"module {module[1]}")
        elif p.file in libraries and (
            _NO_LIBRARY.fullmatch(p.text) or _FOLLOWS.search(p.text)
        ):
            missing |= {f"library {x}" for x in libraries[p.file]}
        else:
            plain.append(p)
            continue
        doubt.append(p)
    return plain, doubt, sorted(missing)


def listed(
    problems: list[Problem], line_of: Callable[[str, int], str], limit: int = 12
) -> str:
    """Show each kind of problem once per file, with the line of source."""
    groups: dict[tuple, list[Problem]] = defaultdict(list)
    for p in sorted(problems, key=lambda p: (not p.error, p.file, p.line)):
        groups[p.file, p.error, p.text].append(p)
    out = []
    for (file, error, text), same in list(groups.items())[:limit]:
        lines = list(dict.fromkeys(p.line for p in same))
        also = (
            f" (also in line {', '.join(map(str, lines[1:8]))})"
            if lines[1:]
            else ""
        )
        kind = "" if error else "warning: "
        out.append(
            f"{file}:{same[0].line}:{same[0].column}: {kind}{text}{also}"
        )
        if source := line_of(file, same[0].line).strip():
            out.append(f"    {source[:110]}")
    if len(groups) > limit:
        out.append(f"... and {len(groups) - limit} more kinds of problems")
    return "\n".join(out)


def count(n: int, what: str) -> str:
    return f"{n} {what}{'' if n == 1 else 's'}"


def _affected(plain, names, before):
    """Separate selected files from new errors introduced in dependencies."""
    known = {(p.file, p.text) for p in before.problems} if before else set()
    own = [p for p in plain if p.file in names]
    others = [
        p
        for p in plain
        if p.error and p.file not in names and (p.file, p.text) not in known
    ]
    return own, others


def _missing(doubt, missing, names, line_of):
    doubt = [p for p in doubt if p.file in names]
    if not doubt:
        return ""
    return (
        f"Not in the project: {', '.join(missing)}. "
        "If it belongs to the FPGA vendor or to another library, "
        "ignore what follows from it:\n" + listed(doubt, line_of, 5)
    )


def report(
    names: list[str], look: Look | None, before: Look | None, line_of
) -> tuple[str, int]:
    """Summarize errors, including only new ones in other files."""

    what = ", ".join(names) if len(names) < 6 else f"{len(names)} files"
    if look is None:
        return (
            f"Nothing to compile in {what}: no other file includes it.",
            0,
        )
    plain, doubt, missing = unclear(look.problems)
    own, others = _affected(plain, names, before)
    errors = sum(p.error for p in own)
    out = [f"{count(errors, 'error') if errors else 'No errors'} in {what}."]
    if own:
        out.append(listed(own, line_of))
    if others:
        new = "" if before is None else "new "
        out.append(
            f"{count(len(others), new + 'error')} in files that belong to it:"
        )
        out.append(listed(others, line_of, 6))
    if detail := _missing(doubt, missing, names, line_of):
        out.append(detail)
    return "\n".join(out), errors + len(others)
