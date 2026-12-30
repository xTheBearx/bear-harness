"""Trace the signal values and assignments behind a failed HDL check."""

from __future__ import annotations

import json
import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .hdl_checks import named_in_check, signals_of
from .hdl_compiler import RUN_TIME
from .hdl_index import Source, Together
from .hdl_transcript import Said, femto


def value_text(value: dict) -> str:
    bits, text = value.get("bits") or "", value.get("text") or ""
    if len(bits) < 2 or set(bits) - {"0", "1"}:
        return bits if 0 < len(bits) <= 64 else text
    number = int(bits, 2)
    if len(bits) <= 16:
        return f"{number} ({bits})"
    return (
        f"{number}"
        if number < 10
        else f"{number} (0x{number:x})"
        if len(bits) <= 64
        else text
    )


def _names(statement: str, node: dict) -> bool:
    """Check whether a statement names this signal, including in loop steps."""
    name = node["signal"].rpartition(".")[2].partition("[")[0]
    return bool(
        re.search(rf"(?<!\w){re.escape(name)}(?!\w)", statement, re.IGNORECASE)
    )


def _append_write(out, rest, node):
    write = node.get("write") or {}
    statement = write.get("statement") or {}
    value = value_text(node["value"])
    what = f"{node['signal']} = {value} since {node['since_text']}"
    if node["steps_back"] > 1 and len(out) > 1:
        rest.append(f"{node['signal'].rpartition('.')[2]} = {value}")
    elif statement.get("file") and _names(statement.get("text") or "", node):
        place = f"{statement['file']}:{statement['line']}".replace("\\", "/")
        code = " ".join(statement["text"].split())[:100]
        out.append(f"{'  ' * node['steps_back']}{what}, set in {place}: {code}")
    elif not node["steps_back"]:
        out.append(what)


def cause(answer: dict, margin: int = 0) -> str:
    """Summarize hcomp writes chain, allowing for time rounding."""

    top = answer["at"]
    nodes = sorted(answer.get("nodes", []), key=lambda n: n["steps_back"])
    out, rest = [], []
    for node in nodes:
        _append_write(out, rest, node)
    before = top.get("before")
    if (
        before
        and femto(top["time_text"]) - femto(top["since_text"]) <= 2 * margin
    ):
        out.insert(
            1,
            "  (it changed just then; before that it was "
            f"{value_text(before['value'])})",
        )
    if rest:
        out.append(f"    with {', '.join(rest[:8])}")
    return "\n".join(out)


@dataclass(frozen=True)
class RunPlan:
    """Exact source set, timing and options for execution or a trace replay."""

    top: str
    bench: Source
    together: Together
    stop_time: str
    timeout: int
    args: list[str]
    files: list[str]
    unit_of: Callable[[str], int]


class FailureTrace:
    """Replay one error using the same compiler arguments and source files."""

    def __init__(self, plan: RunPlan, first: Said):
        self.plan = plan
        self.first = first
        self.scope = first.scope or plan.top
        # Verilog rounds times to whole units, with half a unit of error.
        self.margin = 0 if plan.bench.vhdl else plan.unit_of(first.file) // 2
        self.at = first.at + self.margin

    def _args(self, record):
        args = self.plan.args
        if "--stop-time" in args:
            place = args.index("--stop-time")
            args = args[:place] + args[place + 2 :]
        more = ["--stop-time", f"{max(self.at, 1)}fs", "--writes", record]
        return [*args, *more, *self.plan.files]

    async def _ask(self, run, record, name):
        scope, bench, at = self.scope, self.plan.bench, self.at
        said: list[str] = []
        path = f"{scope}.{name}"
        question = [
            "writes",
            "chain",
            record,
            "--time",
            f"{at}fs",
            "--depth",
            "2",
        ]
        question += ["--signal", path.lower() if bench.vhdl else path]
        await run(question, 10, lambda x: said.append(x) or True)
        try:
            return json.loads("\n".join(said))
        except ValueError:
            return None  # it is not a signal

    async def explain(self, run, text, sources):
        """Rerun up to the first error and trace the statements behind it."""
        first, bench = self.first, self.plan.bench
        source = sources.get(first.file)
        names = []
        if source and (source is bench or first.scope):
            names = named_in_check(text(source.name), first.line, source.vhdl)
        with tempfile.TemporaryDirectory(prefix="bear-harness-") as folder:
            record = str(Path(folder, "writes"))
            await run(self._args(record), RUN_TIME, lambda _: True)

            async def ask(name):
                return await self._ask(run, record, name)

            out = []
            for name in names[:8]:
                if len(out) < 3 and (answer := await ask(name)):
                    out.append(cause(answer, self.margin))
            if out:
                return "What led to the first one:\n" + "\n".join(out)
            if self.scope == self.plan.top:
                return await self._bench_values(text, ask)
            return ""

    async def _bench_values(self, text, ask):
        """A procedure may hide local names. Show visible bench signals."""
        bench, top = self.plan.bench, self.plan.top
        values = []
        for name in signals_of(text(bench.name), bench.vhdl)[:12]:
            if answer := await ask(name):
                values.append(f"{name} = {value_text(answer['at']['value'])}")
        return (
            f"Signals of {top} at that time: {', '.join(values)}"
            if values
            else ""
        )
