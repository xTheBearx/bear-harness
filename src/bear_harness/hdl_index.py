"""Index VHDL and Verilog sources and build ordered dependency groups."""

from __future__ import annotations

import os
import re
from collections import defaultdict, deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from .tools import decode, is_secret

VHDL = {".vhd", ".vhdl", ".vht"}
VERILOG = {".v", ".sv"}
HEADERS = {".vh", ".svh"}
# Folders in which FPGA tools keep what they made from the sources.
MADE = (
    ".cache",
    ".gen",
    ".hw",
    ".ip_user_files",
    ".runs",
    ".sim",
    "incremental_db",
    "xsim.dir",
)


@dataclass(eq=False)
class Source:
    name: str  # the path from the project folder
    vhdl: bool
    units: set[str] = field(
        default_factory=set
    )  # entities, packages, modules ... it declares
    tops: set[str] = field(
        default_factory=set
    )  # those of them that can be simulated
    parts: set[str] = field(
        default_factory=set
    )  # those it has a body or an architecture of
    words: set[str] = field(default_factory=set)
    members: set[tuple[str, str]] = field(
        default_factory=set
    )  # (library, unit) it names
    includes: set[str] = field(
        default_factory=set
    )  # "" for one that a macro names


_VHDL_NOISE = re.compile(r'"(?:[^"\n]|"")*"|--[^\n]*|/\*.*?\*/', re.DOTALL)
_VERILOG_NOISE = re.compile(
    r'"(?:[^"\\\n]|\\.)*"|//[^\n]*|/\*.*?\*/', re.DOTALL
)
_VHDL_UNIT = re.compile(
    r"\b(?:entity|package|context|configuration)\s+"
    r"(?!body\b)(\w+)\s+(?:is|of)\b"
)
_VHDL_PART = re.compile(
    r"\b(?:architecture\s+\w+\s+of|package\s+body)\s+(\w+)\s+is\b"
)
_VERILOG_UNIT = re.compile(
    r"(?<!virtual )\b(?:module|macromodule|interface"
    r"|package|program|primitive)\s+"
    r"(?:automatic\s+|static\s+)?(?!class\b)(\w+)"
)
_INCLUDE = re.compile(r'`include\s*(?:"([^"\n]+)")?')


def without_noise(text: str, vhdl: bool, strings: bool = False) -> str:
    """Strip noise while preserving line numbers and optionally strings."""
    noise = _VHDL_NOISE if vhdl else _VERILOG_NOISE
    return noise.sub(
        lambda m: (
            m[0]
            if strings and m[0][0] == '"'
            else " " + "\n" * m[0].count("\n")
        ),
        text,
    )


def read_source(name: str, text: str) -> Source:
    vhdl = Path(name).suffix.lower() in VHDL
    code = without_noise(text, vhdl).casefold()
    source = Source(name, vhdl, words=set(re.findall(r"\w+", code)))
    if vhdl:
        source.units = set(_VHDL_UNIT.findall(code))
        source.tops = set(
            re.findall(
                r"\b(?:entity|configuration)\s+(\w+)\s+(?:is|of)\b", code
            )
        )
        source.parts = set(_VHDL_PART.findall(code))
        lists = re.findall(r"\blibrary\s+([\w\s,]+);", code)
        libraries = {n for x in lists for n in re.split(r"[\s,]+", x)} - {
            "ieee",
            "std",
            "",
        }
        pairs = re.findall(r"\b(\w+)\s*\.\s*(\w+)", code)
        source.members = {p for p in pairs if p[0] in libraries | {"work"}}
    else:
        source.units = set(_VERILOG_UNIT.findall(code))
        source.tops = set(
            re.findall(r"\bmodule\s+(?:automatic\s+|static\s+)?(\w+)", code)
        )
        kept = without_noise(text, vhdl, strings=True)
        source.includes = {x.replace("\\", "/") for x in _INCLUDE.findall(kept)}
    return source


def _near(name: str, other: str) -> int:
    """How many folders two files have in common, less those between them."""
    a, b = name.split("/")[:-1], other.split("/")[:-1]
    same = len(os.path.commonprefix([a, b]))
    return 3 * same - len(a) - len(b)


@dataclass
class Together:
    """Files to be given to hcomp at once."""

    libraries: list[
        tuple[str, list[str]]
    ]  # that of the first file asked for is the last
    folders: list[str]  # with files to include
    names: set[str]  # all of them, included ones too


def _is_source(path: Path) -> bool:
    if path.suffix.lower() not in VHDL | VERILOG | HEADERS:
        return False
    return not any(p.lower().endswith(MADE) for p in path.parts[:-1])


def _compilation_units(found, included) -> list[Source]:
    """Order packages before Verilog modules. Headers compile by inclusion."""
    used = [
        s
        for s in found.values()
        if s.name not in included and Path(s.name).suffix.lower() not in HEADERS
    ]
    used.sort(key=lambda s: not s.vhdl and "package" not in s.words)
    return used


def _place_dependencies(waiting, places, units):
    """References to work inherit the declaring file's library."""
    while waiting:
        source, library = waiting.pop()
        if library in places[source.name]:
            continue
        places[source.name].add(library)
        for lib, unit in source.members:
            if lib == "work":
                waiting.extend((s, library) for s in units[unit])


class Index:
    """The HDL files of the project, and what each declares and names."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.sources: dict[str, Source] = {}
        self._read: dict[str, tuple[tuple[int, int], Source]] = {}
        self._units: dict[str, list[Source]] = {}
        self._parts: dict[str, list[Source]] = {}

    def refresh(self, names: Iterable[str]) -> None:
        """Read the files that changed since the last time."""
        read = {}
        for name in names:
            path = Path(name)
            if not _is_source(path):
                continue
            try:
                full = self.root / path
                if full.is_symlink() and not full.resolve().is_relative_to(
                    self.root
                ):
                    continue
                info = full.stat()
                stamp = (info.st_mtime_ns, info.st_size)
                if (old := self._read.get(name)) and old[0] == stamp:
                    read[name] = old
                elif info.st_size < 5_000_000:
                    text = decode(full.read_bytes())[0]
                    read[name] = (stamp, read_source(name, text))
            except OSError:
                continue  # deleted or locked just now: read at the next look
        self.fill({name: source for name, (_, source) in read.items()})
        self._read = read

    def fill(self, sources: dict[str, Source]) -> None:
        self.sources = sources
        units, parts = defaultdict(list), defaultdict(list)
        for source in sources.values():
            for unit in source.units:
                units[unit].append(source)
            for unit in source.parts:
                parts[unit].append(source)
        self._units, self._parts = dict(units), dict(parts)

    def _nearest(self, unit: str, name: str) -> Source | None:
        """Prefer the declaration closest to the requesting file."""
        found = self._units.get(unit, [])
        return max(
            found, key=lambda s: (_near(s.name, name), s.name), default=None
        )

    def declaring(self, unit: str) -> Source | None:
        """The file with this entity or module."""
        source = self._nearest(unit.casefold(), "")
        return source if source and unit.casefold() in source.tops else None

    def _included(self, source: Source) -> list[tuple[Source | None, str]]:
        """Return the files included by source and their include directories."""
        out = []
        for wanted in source.includes:
            wanted = os.path.normpath(wanted).replace("\\", "/")
            fits = [
                n
                for n in self.sources
                if n == wanted or n.endswith("/" + wanted)
            ]
            if fits:
                name = max(fits, key=lambda n: (_near(n, source.name), n))
                out.append(
                    (
                        self.sources[name],
                        name[: -len(wanted)].rstrip("/") or ".",
                    )
                )
        return out

    def foreign(self, names: Iterable[str]) -> str:
        """Report includes that need approval before hcomp can read them."""
        for name in names:
            source = self.sources[name]
            known = {file.name for file, _ in self._included(source)}
            for wanted in source.includes:
                if reason := self._foreign_file(name, wanted, known):
                    return reason
        return ""

    def _foreign_file(self, name, wanted, known):
        if not wanted:
            return f"{name} includes a file that a macro names"
        for start in (self.root, (self.root / name).parent):
            file = Path(os.path.normpath(start / wanted))
            if not file.is_file():
                continue
            if not file.resolve().is_relative_to(self.root):
                return (
                    f"{name} includes {wanted}, which is "
                    "outside the project folder"
                )
            inside = file.relative_to(self.root)
            if inside.as_posix() not in known and is_secret(inside):
                return f"{name} includes {wanted}, which may hold secrets"
        return ""

    def users(self, names: Iterable[str]) -> list[str]:
        """The files that use what these declare."""
        out = []
        for name in names:
            if not (source := self.sources.get(name)):
                continue
            declared = source.units | source.parts
            for other in self.sources.values():
                uses = any(
                    self._nearest(u, other.name) is source
                    for u in declared & other.words
                )
                bodies = (source.parts - source.units) & other.units
                if other is not source and (
                    uses
                    or bodies
                    or any(s is source for s, _ in self._included(other))
                ):
                    out.append(other.name)
        return list(dict.fromkeys(out))

    def together(self, names: list[str]) -> Together:
        """These files with every file they need."""
        first = names[0]
        chosen: dict[str, Source] = {}
        found: dict[str, Source] = {}
        included: set[str] = set()
        folders: dict[str, None] = {}
        waiting = deque(self.sources[n] for n in names if n in self.sources)
        for source in waiting:
            for unit in source.units:
                chosen.setdefault(unit, source)
        while waiting:
            source = waiting.popleft()
            if source.name in found:
                continue
            found[source.name] = source
            for file, folder in self._included(source):
                folders[folder] = None
                included.add(file.name)
                waiting.append(file)
            waiting.extend(
                dependency
                for dependency in self._dependencies(source, first, chosen)
                if dependency.name not in found
            )
        used = _compilation_units(found, included)
        return Together(self._libraries(used, first), list(folders), set(found))

    def _dependencies(
        self, source: Source, first: str, chosen: dict[str, Source]
    ) -> Iterable[Source]:
        """Prefer explicit inputs, then declarations nearest the entry point."""
        for unit in sorted(
            source.words & (self._units.keys() | self._parts.keys())
        ):
            if unit not in chosen and (near := self._nearest(unit, first)):
                chosen[unit] = near
            main = chosen.get(unit)
            if main:
                yield main
            yield from self._bodies(unit, main, first)

    def _bodies(
        self, unit: str, main: Source | None, first: str
    ) -> Iterable[Source]:
        """Keep all equally near bodies, excluding duplicate declarations."""
        anchor = main.name if main else first
        distances = {
            source: _near(source.name, anchor)
            for source in self._parts.get(unit, [])
            if source is main or unit not in source.units
        }
        if distances:
            closest = max(distances.values())
            for source, score in distances.items():
                if score == closest:
                    yield source

    def _libraries(
        self, used: list[Source], first: str
    ) -> list[tuple[str, list[str]]]:
        """Compile the entry point's library last."""
        placed = self._placed(used)
        last = min(placed.get(first, ["work"]), key=lambda x: x != "work")
        libraries = defaultdict(list)
        for source in used:
            for library in placed[source.name]:
                libraries[library].append(source.name)
        order = sorted(libraries, key=lambda x: (x == last, x == "work", x))
        return [(x, libraries[x]) for x in order]

    @staticmethod
    def _placed(sources: list[Source]) -> dict[str, list[str]]:
        """The libraries of each file: those it is named in, else work."""
        places: dict[str, set[str]] = defaultdict(set)
        units = defaultdict(list)
        for source in sources:
            for unit in source.units | source.parts:
                units[unit].append(source)
        waiting = [
            (s, lib)
            for x in sources
            for lib, u in x.members
            if lib != "work"
            for s in units[u]
        ]
        _place_dependencies(waiting, places, units)
        waiting += [(s, "work") for s in sources if not places[s.name]]
        _place_dependencies(waiting, places, units)
        return {name: sorted(libs) for name, libs in places.items()}
