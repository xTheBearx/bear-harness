"""Fit proposed edits to the original spacing and indentation."""

from __future__ import annotations


def _lead(line: str) -> str:
    return line[: len(line) - len(line.lstrip())]


def _words(line: str) -> str:
    return " ".join(line.split())


def _places(keys, sought):
    size = len(sought)
    return [
        i for i in range(len(keys) - size + 1) if keys[i : i + size] == sought
    ]


def _nonblank(part):
    return [i for i, line in enumerate(part) if line.strip()]


def _spaced(
    lines: list[str], old: list[str], new: list[str]
) -> tuple[str, str] | None:
    """The same edit with as many blank lines between its lines as the file has.

    AIs and chat pages often drop or add blank lines. None if this gives no
    single place.
    """

    there, wanted = _nonblank(lines), _nonblank(old)
    size = len(wanted)
    if size < 2 or wanted[0] or wanted[-1] != len(old) - 1:
        return None
    keys, sought = (
        [_words(lines[i]) for i in there],
        [_words(old[i]) for i in wanted],
    )
    places = _places(keys, sought)
    if len(places) != 1:
        return None
    at = there[places[0] : places[0] + size]
    return _align_gaps(old, wanted, at, new)


def _align_gaps(old, wanted, at, new):
    gaps: dict[tuple[str, str, int], int] = {}
    out = [old[0]]
    for a, b, x, y in zip(wanted, wanted[1:], at, at[1:], strict=False):
        if gaps.setdefault((old[a], old[b], b - a), y - x) != y - x:
            return None
        out += [""] * (y - x - 1) + [old[b]]
    if out == old:
        return None
    result = _nonblank(new)
    fresh = new[: result[0] + 1] if result else new
    for a, b in zip(result, result[1:], strict=False):
        fresh += [""] * (gaps.get((new[a], new[b], b - a), b - a) - 1) + [
            new[b]
        ]
    return "\n".join(out), "\n".join(
        fresh + (new[result[-1] + 1 :] if result else [])
    )


def _tab_widths(a: str, b: str):
    for spaces, tabs in ((a, b), (b, a)):
        if spaces and tabs and not spaces.strip(" ") and not tabs.strip("\t"):
            yield len(spaces) // len(tabs)


def _indent_mapping(wanted, have):
    kept, indents, widths = {}, {}, []
    for w, h in zip(wanted, have, strict=True):
        if kept.setdefault(w, h) != h:
            return None  # repeated context maps to different original lines
        if w.strip():
            a, b = _lead(w), _lead(h)
            if indents.setdefault(a, b) != b:
                return None  # one indentation stands for two in the file
            widths.extend(_tab_widths(a, b))
    indents.setdefault("", "")
    width = max(widths, default=4) or 4
    return kept, indents, width


def _reindent(wanted: list[str], have: list[str], new: str) -> list[str] | None:
    """Map indentation and unchanged lines back to the original file."""
    mapping = _indent_mapping(wanted, have)
    if mapping is None:
        return None
    kept, indents, width = mapping
    tabs = any("\t" in _lead(h) for h in have)

    def indented(line: str) -> str:
        lead = _lead(line)
        if lead not in indents:
            known = max((k for k in indents if lead.startswith(k)), key=len)
            deep = lead[len(known) :].expandtabs(width)
            if tabs:
                deep = "\t" * (len(deep) // width) + " " * (len(deep) % width)
            return indents[known] + deep + line.lstrip()
        return indents[lead] + line.lstrip()

    return [
        kept[n] if n in kept else indented(n) if n.strip() else n
        for n in new.split("\n")
    ]


def fit(text: str, old: str, new: str) -> str | None:
    """Apply an edit only if the original lines have one unambiguous match."""
    lines, wanted = text.split("\n"), old.split("\n")
    if not any(w.strip() for w in wanted):
        return None
    keys, sought, size = (
        [_words(x) for x in lines],
        [_words(w) for w in wanted],
        len(wanted),
    )
    places = _places(keys, sought)
    if not places and (edit := _spaced(lines, wanted, new.split("\n"))):
        return fit(text, *edit)
    if len(places) != 1:
        return None
    have = lines[places[0] : places[0] + size]
    result = _reindent(wanted, have, new)
    if result is None:
        return None
    return "\n".join(lines[: places[0]] + result + lines[places[0] + size :])


def closest(text: str, old: str) -> str:
    """The part of a file most like the lines looked for, so the AI can copy
    it."""
    lines, sought = text.split("\n"), [_words(w) for w in old.split("\n")]
    if len(lines) > 20_000 or len(sought) > 60:
        return ""
    keys = [_words(x) for x in lines]

    def score(i: int) -> int:
        return sum(
            bool(k) and k == s
            for k, s in zip(keys[i : i + len(sought)], sought, strict=False)
        )

    best = max(range(len(lines)), key=score)
    if not score(best):
        return ""
    return "\nThe closest part of the file is:\n" + "\n".join(
        lines[best : best + len(sought)]
    )
