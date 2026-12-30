"""Parse simulator times, diagnostics, completion and printed output."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

MANY_ERRORS = 1000  # a run with so many is ended

UNITS = {
    "fs": 1,
    "ps": 10**3,
    "ns": 10**6,
    "us": 10**9,
    "ms": 10**12,
    "s": 10**15,
    "sec": 10**15,
}


def femto(text: str) -> int:
    """A time such as "1.5 us" in femtoseconds."""
    found = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([a-z]+)", text.strip().lower())
    if not found or found[2] not in UNITS:
        raise ValueError(text)
    whole, _, part = found[1].partition(".")
    unit = UNITS[found[2]]
    return int(whole) * unit + int(part or 0) * unit // 10 ** len(part)


def readable(fs: int) -> str:
    """Format femtoseconds using the largest unit giving a short number."""
    name = next(
        (n for n in ("s", "ms", "us", "ns", "ps") if fs and fs >= UNITS[n]),
        "fs",
    )
    number = f"{fs / UNITS[name]:.6f}".rstrip("0").rstrip(".") if fs else "0"
    return f"{number} {name if fs else 'ns'}"


@dataclass
class Said:
    """A report of the design while it ran."""

    kind: str  # note, warning, error or failure
    file: str
    line: int
    text: str
    at: int | None = None  # in femtoseconds
    scope: str = ""

    def __str__(self) -> str:
        when = "" if self.at is None else f"{readable(self.at)}, "
        message = self.text or "the assertion failed"
        return f"{when}{self.file}:{self.line}: {message}"


_VHDL_SAID = re.compile(
    r"(.+?):(\d+):\d+:@([\d.]+\s*[munpf]?s):"
    r"\(\w+ (note|warning|error|failure)\): ?(.*)"
)
_VERILOG_SAID = re.compile(r"(ERROR|FATAL|WARNING|INFO): (.+?):(\d+): ?(.*)")
_VERILOG_TIME = re.compile(r"\s+Time: (\d+)\s+Scope: (\S+)\s*")
_FINISHED = re.compile(
    r"simulation (?:finished|stopped) @(\S+)(?: with status \d+)?"
)
_STOPPED = re.compile(
    r"(?:ghdl:info: )?simulation stopped by --stop-time @(.+)"
)
_CALLED = re.compile(
    r".+:\d+: \$(?:finish|stop) called at (\d+) \((\d+)(\w+)\)"
)
_BROKE = re.compile(r"(?:ghdl:error|hcomp(?: sim)?): (?:error: )?(.*)")
_CHATTER = re.compile(
    r"  instance: /.*|\*\* VVP Stop.*"
    r"|> \*\* Continue \*\*|\*\* Flushing output.*"
    r"|\*\* Current simulation time.*"
)
_KINDS = {
    "ERROR": "error",
    "FATAL": "failure",
    "WARNING": "warning",
    "INFO": "note",
}
_FAIL_WORD = re.compile(
    r"\b(?:FAIL|FAILED|FAILURE|MISMATCH)\b|(?<![\w-])ERROR\s*[:!]"
    r"|^\W*(?i:error|fail\w*|mismatch)\b"
)
_FAIL_NONE = re.compile(
    r"\b(?:0|no|zero|without)\s+(?:\w+\s+)?(?:fail\w*|errors?|mismatch\w*)"
    r"|\b(?:fail\w*|errors?|mismatch\w*)(?:\s+\w+)?\s*[:=]\s*0\b",
    re.IGNORECASE,
)
_THE_END = re.compile(
    r"\b(?:end of|end)\s+(?:the\s+)?(?:simulation|sim|test\w*)\b"
    r"|\b(?:simulation|sim|tests?|testbench|all)\b.*\b"
    r"(?:done|over|ended|finished|completed?|passed)\b",
    re.IGNORECASE,
)


class Transcript:
    """Reads what a run prints, line by line, and keeps what matters of it."""

    def __init__(
        self, unit_of: Callable[[str], int] = lambda _: UNITS["s"]
    ) -> None:
        self.unit_of = unit_of  # Femtoseconds per Verilog time unit.
        self.counts = dict.fromkeys(("note", "warning", "error", "failure"), 0)
        self.errors: list[Said] = []
        self.last: Said | None = None  # the last error
        self.log: list[str] = []  # all of it but the times
        self.printed: list[str] = []
        self.claims: list[str] = []  # printed lines that speak of a failure
        self.library = 0  # warnings of the IEEE packages
        self.broke: list[str] = []
        self.end: int | None = None
        self.stopped = False  # by the time to stop
        self._open: Said | None = None  # its time is on the next line

    def take(self, line: str) -> bool:
        """Returns whether to go on."""
        line = line.rstrip()
        if self._open and (found := _VERILOG_TIME.fullmatch(line)):
            self._open.at = int(found[1]) * self.unit_of(self._open.file)
            self._open.scope, self._open = found[2], None
        elif found := _VHDL_SAID.fullmatch(line):
            self._add(
                Said(
                    found[4], found[1], int(found[2]), found[5], femto(found[3])
                )
            )
        elif found := _VERILOG_SAID.fullmatch(line):
            self._open = Said(
                _KINDS[found[1]], found[2], int(found[3]), found[4]
            )
            self._add(self._open)
        else:
            self._outcome(line)
        return self.counts["error"] + self.counts["failure"] < MANY_ERRORS

    def _outcome(self, line: str) -> None:
        if found := _FINISHED.fullmatch(line):
            self.end = femto(found[1])
        elif found := _STOPPED.fullmatch(line):
            self.end, self.stopped = femto(found[1]), True
        elif found := _CALLED.fullmatch(line):
            self.end = int(found[1]) * int(found[2]) * UNITS.get(found[3], 1)
        elif found := _BROKE.fullmatch(line):
            if found[1] not in ("simulation failed", "assertion failed"):
                self.broke.append(found[1])
        elif line.strip() and not _CHATTER.fullmatch(line):
            self._print(line)

    def _add(self, said: Said) -> None:
        if re.search(r"[/\\]src[/\\]ieee", said.file) and said.kind in (
            "note",
            "warning",
        ):
            self.library += 1
            return
        said.file = said.file.replace("\\", "/")
        self.counts[said.kind] += 1
        if said.kind in ("error", "failure"):
            self.last = said
            self.log.append(str(said))
            if len(self.errors) < 20:
                self.errors.append(said)
        else:
            self._print("warning: " * (said.kind == "warning") + said.text)

    def _print(self, line: str) -> None:
        line = line[:200]
        self.log.append(line)
        self.printed.append(line)
        if (
            len(self.claims) < 20
            and _FAIL_WORD.search(line)
            and not _FAIL_NONE.search(line)
        ):
            self.claims.append(line)
        for lines in (self.log, self.printed):
            if len(lines) > 3000:
                del lines[500:1500]

    def only_the_end(self) -> bool:
        """Whether a lone failure just marks the end of a simulation."""

        return (
            len(self.errors) == self.counts["failure"] == 1
            and not self.claims
            and bool(_THE_END.search(self.errors[0].text))
            and not _FAIL_WORD.search(self.errors[0].text)
        )


def shown_lines(lines: list[str], limit: int = 14) -> str:
    if len(lines) > limit + 1:
        cut = len(lines) - limit
        lines = [
            *lines[: limit // 2],
            f"[{cut} more lines]",
            *lines[-(limit - limit // 2) :],
        ]
    return "\n".join(f"  {x}" for x in lines)


def time_unit(text: str) -> int | None:
    """The unit of the times in a Verilog file, in femtoseconds."""
    found = re.search(r"^[ \t]*`timescale\s+(\d+)\s*(\w+)", text, re.MULTILINE)
    found = found or re.search(r"\btimeunit\s+(\d+)\s*(\w+)", text)
    return (
        int(found[1]) * UNITS[found[2]] if found and found[2] in UNITS else None
    )
