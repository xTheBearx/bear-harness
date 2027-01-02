"""Checks and simulates VHDL and Verilog with hcomp, the program of hdl-compile.

Find related source files and summarize compiler and simulation output
for chat sites with short message limits.
"""

from __future__ import annotations

import re
import tempfile
import time
from pathlib import Path

from .approvals import Ask
from .hdl_checks import Check, checks_in, named_in_check, signals_of, unfinished
from .hdl_compiler import (
    CHECK_TIME,
    LONGEST_COMMAND,
    RUN_TIME,
    STANDARDS,
    Compiler,
    HdlSettings,
    has_server,
    program_version,
)
from .hdl_diagnostics import Look, Problem, count, listed, report, unclear
from .hdl_index import (
    HEADERS,
    MADE,
    VERILOG,
    VHDL,
    Index,
    Source,
    Together,
    read_source,
    without_noise,
)
from .hdl_trace import FailureTrace, RunPlan, cause, value_text
from .hdl_transcript import (
    MANY_ERRORS,
    UNITS,
    Said,
    Transcript,
    femto,
    readable,
    shown_lines,
    time_unit,
)
from .hdl_verdict import RunReport, Simulation
from .record import note
from .tools import Tool, ToolError, file_filter

# Preserve the public imports used by the editor, agent and HDL integrations.
__all__ = [
    "VHDL",
    "VERILOG",
    "HEADERS",
    "STANDARDS",
    "MADE",
    "CHECK_TIME",
    "RUN_TIME",
    "LONGEST_COMMAND",
    "MANY_ERRORS",
    "UNITS",
    "HdlSettings",
    "program_version",
    "has_server",
    "Source",
    "without_noise",
    "read_source",
    "Together",
    "Index",
    "Problem",
    "Look",
    "unclear",
    "listed",
    "count",
    "femto",
    "readable",
    "Said",
    "Transcript",
    "shown_lines",
    "Check",
    "checks_in",
    "unfinished",
    "named_in_check",
    "signals_of",
    "value_text",
    "cause",
    "Hdl",
    "time_unit",
]


class Hdl(Compiler):
    """Use the project compiler to check edits and simulate test benches."""

    def tools(self) -> list[Tool]:
        by_itself = (
            " Files you change are checked by themselves."
            * self.settings.check_edits
        )
        return [
            Tool(
                "check_hdl",
                "Find the compile errors of VHDL and Verilog "
                f"files.{by_itself}",
                {"files?": "name patterns, default all"},
                self.check,
            ),
            Tool(
                "run_test",
                "Simulate a VHDL or Verilog test bench and say whether "
                "it passed, or its first errors and which lines led to them. "
                "The bench must check the results itself (assert, $error) "
                "and end by itself.",
                {
                    "top": "its entity or module",
                    "stop_time?": "such as 10us",
                    "generics?": "such as WIDTH=8, DEPTH=16",
                    "timeout?": "seconds, default 60",
                },
                self.run_test,
            ),
        ]

    @staticmethod
    def is_hdl(name: str) -> bool:
        return Path(name).suffix.lower() in VHDL | VERILOG | HEADERS

    async def look(
        self, names: list[str], before: Look | None = None, users: bool = True
    ) -> Look | None:
        """Find problems here and optionally in current or previous users.

        Return None if there are no files to compile."""

        await self._refresh()
        names = [n for n in names if n in self.index.sources]
        if not names:
            return None
        others = self.index.users(names) if users else []
        others += [
            n
            for n in (before.files if before else [])
            if n in self.index.sources
        ]
        files = list(dict.fromkeys(names + others))
        together = self.index.together(files)
        return (
            Look(files, await self._analyze(together))
            if together.libraries
            else None
        )

    def report(
        self, names: list[str], look: Look | None, before: Look | None = None
    ) -> tuple[str, int]:
        """Summarize errors, including only new ones in other files."""
        return report(names, look, before, self._line)

    async def check(self, files: str = "") -> str:
        """The tool check_hdl."""
        await self._refresh()
        fits = file_filter(files)
        names = [n for n in self.index.sources if fits(Path(n))]
        if not names:
            raise ToolError(
                "No VHDL or Verilog files fit that."
                if files
                else "There are none."
            )
        if look := await self.look(names, users=False):
            look.problems = [p for p in look.problems if p.file in names]
        return self.report(names, look)[0]

    def _benches(self) -> str:
        names = sorted(
            {
                u
                for s in self.index.sources.values()
                for u in s.tops
                if re.search(r"(^|_)(tb|test|bench|testbench)(_|$)", u)
            }
        )
        return f" Test benches here: {', '.join(names[:12])}." if names else ""

    async def run_test(
        self,
        top: str,
        stop_time: str = "",
        generics: str = "",
        timeout: int = RUN_TIME,
    ) -> str:
        """The tool run_test."""
        await self._refresh()
        top = top.strip()
        bench = self._find_bench(top)
        text = self._text(bench.name)
        current = read_source(bench.name, text) if generics else bench
        args = self._run_args(top, current, stop_time, generics)
        together = self.index.together([bench.name])
        await self._prepare(top, together)
        plan = RunPlan(
            top,
            bench,
            together,
            stop_time,
            min(max(timeout, 1), 1800),
            args,
            self._file_args(together),
            self._units(text),
        )
        return await self._simulate(plan)

    def _find_bench(self, top: str) -> Source:
        bench = self.index.declaring(top)
        if not re.fullmatch(r"\w+", top) or not bench:
            raise ToolError(
                f"No entity or module is named {top}.{self._benches()}"
            )
        return bench

    async def _prepare(self, top, together):
        plain, _, missing = unclear(await self._analyze(together))
        if errors := [p for p in plain if p.error]:
            raise ToolError(
                f"NOT RUN: {count(len(errors), 'error')} "
                f"in the files of {top}.\n" + listed(errors, self._line)
            )
        if missing:
            raise ToolError(
                f"NOT RUN: {top} needs what is not in the project: "
                f"{', '.join(missing)}."
            )
        await self._approve(top, together)

    async def _approve(self, top, together):
        opens = self._opens(together)
        detail = "Files: " + ", ".join(
            n for _, names in together.libraries for n in names
        )
        if opens:
            detail += (
                "\n\nIt opens files itself and can write them:\n"
                + "\n".join(opens)
            )
        key = "" if opens else "run_test"
        kind = "outside" if opens else "command"
        refusal = await self.ui.approve(
            Ask(f"Simulate {top}?", detail, key, kind=kind)
        )
        if refusal:
            raise ToolError(refusal)

    def _units(self, text):
        def unit_of(name: str) -> int:
            own = (
                time_unit(self._text(name))
                if name in self.index.sources
                else None
            )
            return own or time_unit(text) or UNITS["s"]

        return unit_of

    async def _simulate(self, plan: RunPlan) -> str:
        run = Transcript(plan.unit_of)
        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="bear-harness-") as folder:
            record = str(Path(folder, "coverage"))
            more = ["--coverage=statement", "--coverage-db", record]
            code, late = await self._hcomp(
                [*plan.args, *more, *plan.files], plan.timeout, run.take
            )
            spent = time.monotonic() - started
            ran = await self._lines_run(record) if not late else {}
        result = Simulation(
            plan.top, run, code, late, plan.timeout, plan.stop_time
        )
        report = RunReport(self._text, self._line, self.keep)
        verdict, told = report.verdict(result, plan.bench, plan.together, ran)
        note("tool", f"simulation: {verdict}, {spent:.1f} s, {run.counts}")
        first = run.errors[0] if run.errors else None
        if (
            verdict == "FAILED"
            and first
            and first.at is not None
            and spent < 20
        ):
            if why := await self._why(plan, first):
                told += f"\n{why}"
        return told

    async def _why(self, plan: RunPlan, first: Said) -> str:
        try:
            trace = FailureTrace(plan, first)
            return await trace.explain(
                self._hcomp, self._text, self.index.sources
            )
        except (ToolError, OSError, ValueError, KeyError, TypeError) as e:
            note("tool", f"no cause found: {type(e).__name__}")
            return ""

    def _run_args(
        self, top: str, bench: Source, stop_time: str, generics: str
    ) -> list[str]:
        args = [
            "sim",
            "--std",
            self.settings.standard if bench.vhdl else "1800-2017",
            "--top",
            top,
        ]
        if stop_time:
            try:
                femto(stop_time)
            except ValueError:
                raise ToolError(
                    "stop_time must be a time with its unit, such as 10us."
                ) from None
            args += ["--stop-time", stop_time.replace(" ", "")]
        for pair in filter(None, re.split(r"[,;\s]+", generics)):
            name, equals, value = pair.partition("=")
            if not equals or not re.fullmatch(r"\w+", name) or not value:
                raise ToolError("generics must look like WIDTH=8, DEPTH=16.")
            if name.casefold() not in bench.words:
                raise ToolError(
                    f"{top} has no generic or parameter named {name}."
                )
            args += ["-g", f"{name}={value}"]
        return args

    def _opens(self, together: Together) -> list[str]:
        """The places where a design opens files, which it then can write."""
        out = []
        for name in sorted(together.names):
            text = self._text(name)
            vhdl = Path(name).suffix.lower() in VHDL
            code = without_noise(text, vhdl)
            pattern = (
                r"\bfile_open\b|\bfile\s+\w+\s*:[^;]*\b(?:is|open)\b"
                if vhdl
                else r"\$fopen\b|\$writemem\w*|\$dumpfile\b|\$system\b|``"
            )
            for found in re.finditer(pattern, code, re.IGNORECASE):
                line = code.count("\n", 0, found.start()) + 1
                source = text.split("\n")[line - 1].strip()
                # Ordinary waveform output in the project needs no prompt.
                if not re.search(
                    r'\$dumpfile\s*\(\s*"[\w-]+\.(?:vcd|fst|lxt)"\s*\)', source
                ):
                    out.append(f"{name}:{line}: {source[:100]}")
        return out[:8]
