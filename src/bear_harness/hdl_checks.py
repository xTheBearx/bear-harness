"""Locate test-bench checks, callers and names of observed signals."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .hdl_index import without_noise
from .hdl_transcript import _FAIL_WORD

_VHDL_WORDS = set(
    """
    assert report severity error failure warning note if elsif then else and
    or not xor nand nor xnor when to downto others is in out true false
    integer image unsigned signed std_logic_vector to_integer to_unsigned
    to_signed to_hstring to_string time now resize rising_edge falling_edge
    abs mod rem sll srl natural
    """.split()
)
_VHDL_ALARM = re.compile(
    r"\bassert\s*\(?\s*false\b[^;]*?\bseverity\s+(?:error|failure)\b"
    r"|\breport\b[^;]*?\bseverity\s+(?:error|failure)\b"
)
_VERILOG_ALARM = re.compile(
    r"\$(?:error|fatal)\b|`uvm_(?:error|fatal)\b|\$display\w*\s*\(\s*\"([^\"]*)"
)
_BRANCH = re.compile(r"(?<!\bend )\b(?:els)?if\b")
_START = re.compile(
    r"\b(?:process|procedure|function|initial|always\w*|task)\b"
)
_CHECK_CALL = re.compile(
    r"(?<!procedure )(?<!function )(?<!task )\b"
    r"(?:check|affirm|expect|verify)\w*\s*\("
)
_TOP_LEVEL = (
    r"\b(?:initial|always\w*|assign|task|function|endmodule|generate)\b"
)
_VHDL_BLOCK = re.compile(
    r"(?<!end )(?<!postponed )\b(process|procedure|function)\b"
    r"(?:(?<!process)\s+(\w+))?"
)
_VERILOG_BLOCK = re.compile(
    r"\b(initial|always\w*|task|function)\b"
    r"(?:(?<=task|tion)\s+(?:automatic\s+)?[^;(]*?(\w+)\s*[;(])?"
)
_CONDITION = re.compile(
    r"\bassert\b(.*?)(?:\breport\b|\bseverity\b|$)", re.I | re.S
)


@dataclass(frozen=True)
class Check:
    line: int  # of the check
    runs: int  # the line that has run if the check was made


def _assertions(code: str, vhdl: bool):
    """Ignore unconditional alarms, properties and informational assertions."""
    for m in re.finditer(r"\bassert\b(?:\s+property\b)?", code):
        if (
            not re.match(r"\s*\(?\s*(?:false|0)\b", code[m.end() :])
            and "property" not in m[0]
        ):
            if (
                not vhdl
                or re.search(
                    r"\bseverity\s+(?:note|warning)\b",
                    code[m.end() :].partition(";")[0],
                )
                is None
            ):
                yield m.start()


def _alarms(code: str, vhdl: bool):
    """Locate the guarding branch that counts as the check running."""
    for m in (_VHDL_ALARM if vhdl else _VERILOG_ALARM).finditer(code):
        if not vhdl and m[1] is not None and not _FAIL_WORD.search(m[1]):
            continue
        statement = max(code.rfind(";", 0, m.start()), 0)
        if "assert" in code[statement : m.start()]:
            continue  # it belongs to an assertion that is there already
        start = max(
            (x.start() for x in _START.finditer(code, 0, m.start())), default=0
        )
        branch = max(
            (x.start() for x in _BRANCH.finditer(code, start, m.start())),
            default=None,
        )
        if branch is not None:
            yield m.start(), branch


def checks_in(text: str, vhdl: bool) -> list[Check]:
    """Locate comparisons, excluding unconditional alarms such as timeouts."""

    code = without_noise(text, vhdl, strings=True)
    if vhdl:
        code = without_noise(code, vhdl).lower()

    def line(at: int) -> int:
        return code.count("\n", 0, at) + 1

    found = {line(at): line(at) for at in _assertions(code, vhdl)}
    for m in _CHECK_CALL.finditer(code):
        found[line(m.start())] = line(m.start())
    for alarm, branch in _alarms(code, vhdl):
        found[line(alarm)] = line(branch)
    return [Check(a, b) for a, b in sorted(found.items())]


def _has_body(code: str, at: int) -> bool:
    """Whether a VHDL subprogram whose head is here is more than declared."""
    depth = 0
    for m in re.compile(r"[();]|\bis\b").finditer(code, at):
        depth += {"(": 1, ")": -1}.get(m[0], 0)
        if not depth and m[0] in (";", "is"):
            return m[0] == "is"
    return False


def _block_end(kind, name, vhdl):
    if not vhdl:
        return re.compile(rf"\bend{kind}\b" if name else _TOP_LEVEL)
    return re.compile(
        rf"\bend(?:\s+postponed)?(?:\s+{kind}\b"
        rf"|\s+{name or kind}\s*;|\s*;)"
    )


def _blocks(code: str, vhdl: bool) -> list[tuple[int, int, str]]:
    """Return first and last lines and names of processes and subprograms."""
    out = []
    for m in (_VHDL_BLOCK if vhdl else _VERILOG_BLOCK).finditer(code):
        kind, name = m[1], m[2] or ""
        if vhdl and name and not _has_body(code, m.end()):
            continue
        end = _block_end(kind, name, vhdl)
        last = end.search(code, m.end())
        first, stop = (
            code.count("\n", 0, at) + 1
            for at in (m.start(), last.start() if last else len(code))
        )
        out.append((first, stop, name))
    return out


def _callers(block, ran, lines):
    first, last, name = block
    # Coverage can still refer to a previous, longer source revision.
    return [
        n
        for n in ran
        if 1 <= n <= len(lines)
        and not first <= n <= last
        and re.search(rf"\b{name}\b", lines[n - 1])
    ]


def unfinished(text: str, vhdl: bool, line: int, ran: dict[int, int]) -> bool:
    """Did the process stop before reaching this line?

    Later statements with nonzero counts in ran indicate a skipped branch."""

    code = without_noise(text, vhdl)
    code = code.lower() if vhdl else code
    blocks = _blocks(code, vhdl)
    lines = code.split("\n")

    def look(line: int, depth: int) -> bool:
        around = [b for b in blocks if b[0] <= line <= b[1]]
        if not around:
            return False
        first, last, name = min(around, key=lambda b: b[1] - b[0])
        if any(times for n, times in ran.items() if line < n <= last):
            return False
        if not name:
            return True
        calls = _callers((first, last, name), ran, lines)
        return depth < 5 and any(look(n, depth + 1) for n in calls)

    return look(line, 0)


def _condition(code: str, start: int, statement: str, vhdl: bool) -> str:
    if vhdl:
        found = _CONDITION.search(statement)
        if found and not re.fullmatch(r"\W*false\W*", found[1], re.I):
            part = found[1]
        else:
            code = code[: start + len(statement)]
            before = re.findall(r"\bif\b(.*?)\bthen\b", code, re.I | re.S)
            part = before[-1] if before else ""
    else:
        end = start + (
            statement.find("$") if "$" in statement else len(statement)
        )
        before = [*re.finditer(r"\b(?:if|assert)\b", code[:end])]
        part = code[before[-1].end() : end] if before else ""
    return part


def named_in_check(text: str, line: int, vhdl: bool) -> list[str]:
    """The names in the condition of the check at this line, in their order."""
    code = without_noise(text, vhdl)
    start = sum(len(x) + 1 for x in code.split("\n")[: line - 1])
    statement = code[start:].partition(";")[0]
    part = _condition(code, start, statement, vhdl)
    part = re.sub(r"\d*'\w+|\$\w+|'.'", " ", part)
    names = re.findall(r"(?<![\w.'])[A-Za-z_]\w*", part)
    if vhdl:
        names = [n.lower() for n in names]
    return list(dict.fromkeys(n for n in names if n not in _VHDL_WORDS))


def signals_of(text: str, vhdl: bool) -> list[str]:
    """The signals a test bench declares."""
    code = without_noise(text, vhdl)
    if vhdl:
        lists = re.findall(r"\bsignal\s+([\w\s,]+?)\s*:", code, re.IGNORECASE)
    else:
        lists = re.findall(
            r"\b(?:reg|wire|logic|bit)\b(?:\s+signed)?"
            r"(?:\s*\[[^\]]*\])*([^;()]*);",
            code,
        )
    firsts = (
        re.match(r"\s*([A-Za-z_]\w*)", x)
        for part in lists
        for x in part.split(",")
    )
    return list(dict.fromkeys(m[1] for m in firsts if m))
