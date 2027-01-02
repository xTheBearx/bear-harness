"""What changed in a copy, and what becomes of it in the project."""

from __future__ import annotations

from dataclasses import dataclass, field

from .copy_snapshots import LINK, MODULE, Side, Snapshots

SHOWN = 1_000_000  # bytes of a file that is shown
READY, MERGED, CLASH, ODD = "ready", "merged", "clash", "odd"


@dataclass(eq=False)
class Item:
    """A file that an agent changed in its copy."""

    path: str  # from the top of the copy
    name: str  # from the project folder
    what: str  # new, changed or deleted
    state: str  # READY, MERGED, CLASH or ODD
    base: Side | None
    ours: Side | None  # in the project now
    theirs: Side | None  # in the copy
    result: Side | None = None  # what the project gets
    before: bytes = b""  # what is shown of it
    after: bytes = b""
    versions: dict[str, bytes | None] = field(default_factory=dict)  # a clash

    @property
    def binary(self) -> bool:
        """Whether some version cannot be shown as text."""
        texts = (self.before, self.after, *self.versions.values())
        return any(b"\0" in text for text in texts if text)

    @property
    def can_go(self) -> bool:
        """Whether nothing has to be decided first."""
        return self.state in (READY, MERGED)


@dataclass(frozen=True)
class Answer:
    """How the user settled a clash: ``ours``, ``theirs``, ``delete``, or
    ``text`` with the text."""

    choice: str
    text: bytes = b""


def _what(base: Side | None, theirs: Side | None) -> str:
    if not theirs:
        return "deleted"
    return "changed" if base else "new"


def _is_odd(*sides: Side | None) -> bool:
    """Links and repositories inside the project are left to the user."""
    return any(s and s.mode in (LINK, MODULE) for s in sides)


class Merge:
    """Bring two sets of changes since the same base together."""

    def __init__(self, shots: Snapshots, base: str) -> None:
        self.shots, self.base = shots, base

    def join(self, base, ours, theirs) -> tuple[str, Side | None]:
        """The state of a file that both may have changed, and the result."""
        if ours in (base, theirs):
            return READY, theirs
        if not (ours and theirs):
            return CLASH, None
        mode = theirs.mode if base and ours.mode == base.mode else ours.mode
        if ours.oid == theirs.oid:
            return MERGED, Side(mode, ours.oid)
        text, clash = self._texts(base, ours, theirs)
        if text is None:
            return CLASH, None
        # The text with its marks is kept for the one who settles it.
        side = Side(mode, self.shots.save(text))
        return (CLASH if clash else MERGED), side

    def _texts(self, *sides: Side | None) -> tuple[bytes | None, bool]:
        """Both changes in one text, if these are texts."""
        oids = [s.oid if s else "" for s in sides]
        there = list(filter(None, oids))
        if max(self.shots.sizes(there).values()) > SHOWN:
            return None, True
        found = self.shots.read(there)
        base, ours, theirs = (found.get(oid, b"") for oid in oids)
        return self.shots.merge(ours, base, theirs)

    def items(self, project: str, copy: str, place: str = "") -> list[Item]:
        """The changes of a copy that the project does not have yet, for the
        files under ``place``."""
        ours = self.shots.changes(self.base, project)
        theirs = self.shots.changes(self.base, copy)
        found = []
        for path, (base, their) in sorted(theirs.items()):
            our = ours[path][1] if path in ours else base
            if our == their or not path.startswith(place):
                continue
            odd = _is_odd(base, our, their)
            state, result = (ODD, None) if odd else self.join(base, our, their)
            what, name = _what(base, their), path.removeprefix(place)
            found.append(
                Item(path, name, what, state, base, our, their, result)
            )
        self._load(found)
        return found

    def _load(self, items: list[Item]) -> None:
        """Read what is shown of each file."""
        sides = [s for i in items for s in (i.base, i.ours, i.theirs, i.result)]
        oids = [s.oid for s in sides if s and s.mode != MODULE]
        sizes = self.shots.sizes(oids).items()
        texts = self.shots.read(oid for oid, size in sizes if size <= SHOWN)
        for item in items:
            item.before = _text(texts, item.ours, b"")
            item.after = _text(texts, item.result, b"")
            if item.state == CLASH:
                item.versions = {
                    "base": _text(texts, item.base, None),
                    "ours": _text(texts, item.ours, None),
                    "theirs": _text(texts, item.theirs, None),
                    "working": _text(texts, item.result, None),
                }


def _text(texts: dict, side: Side | None, absent: bytes | None):
    """What is in a version. One that is too long counts as binary."""
    return texts.get(side.oid, b"\0") if side else absent
