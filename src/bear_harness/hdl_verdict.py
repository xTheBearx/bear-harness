"""Classify simulator failures, time limits and unreached checks."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .hdl_checks import Check, checks_in, unfinished
from .hdl_diagnostics import count
from .hdl_index import VHDL, Source, Together
from .hdl_transcript import MANY_ERRORS, Transcript, readable, shown_lines


@dataclass(frozen=True)
class Simulation:
    """Simulator output, process status and the two independent time limits."""

    top: str
    run: Transcript
    code: int | None
    late: bool
    timeout: int
    stop_time: str

    def failure(self, errors: int, ended: bool) -> tuple[str, list[str]] | None:
        """Prefer reported errors over printed failures and process status."""
        run = self.run
        if errors:
            return "FAILED", self._errors(errors)
        if run.claims:
            return "FAILED", [
                f"{self.top} reported no error, but printed:\n"
                f"{shown_lines(run.claims, 6)}"
            ]
        if ended:
            return None
        if run.broke:
            if run.broke[0].startswith("not supported"):
                return "NOT RUN", self._unsupported(run.broke[0])
            return "FAILED", [
                f"the run of {self.top} broke off: {'; '.join(run.broke[:3])}"
            ]
        if self.code:
            return "FAILED", [
                f"the run of {self.top} ended with exit code {self.code}."
            ]
        return None

    def _errors(self, errors: int) -> list[str]:
        many = " (ended because of so many)" if errors >= MANY_ERRORS else ""
        out = [f"{count(errors, 'error')} in {self.top}{many}. The first:"]
        out.extend(f"  {error}" for error in self.run.errors[:4])
        if errors > 4:
            out.append(
                f"  ... and {errors - 4} more, the last: {self.run.last}"
            )
        if self.late:
            out.append(
                f"It was still running after {self.timeout} seconds "
                "and was ended."
            )
        return out

    def _unsupported(self, reason: str) -> list[str]:
        out = [
            f"hcomp cannot simulate {self.top}: {reason}. "
            "That is no error in it."
        ]
        if found := re.search(
            r"the object (\w+) is not elaborated here", reason
        ):
            out.append(
                f"If {found[1]} is a parameter of a procedure that uses it "
                "as the index of a signal it assigns to, copy it to a "
                "variable of the procedure and use that."
            )
        return out


@dataclass(frozen=True)
class Coverage:
    """Statement counts and checks in the current test bench."""

    checks: list[Check]
    waiting: list[str]
    skipped: list[str]
    measured: bool

    def unreached(self):
        checks, waiting = self.checks, self.waiting
        some = f"{len(waiting)} of its {len(checks)} checks"
        some = some if len(waiting) < len(checks) else "its checks"
        return f"{some} never ran:\n{shown_lines(waiting, 6)}"

    def summary(self):
        skipped, checks = self.skipped, self.checks
        if skipped:
            return (
                f"{len(skipped)} of its {len(checks)} checks did not run, "
                "as they are in a branch that was not taken:\n"
                f"{shown_lines(skipped, 3)}"
            )
        if self.measured:
            many = (
                "Its check"
                if len(checks) == 1
                else f"All {len(checks)} of its checks"
            )
            return f"{many} ran."
        return ""


class RunReport:
    """Summarize one simulation using its source text and retained output."""

    def __init__(self, text, line, keep):
        self._text = text
        self._line = line
        self.keep = keep

    def _missed(
        self,
        bench: Source,
        checks: list[Check],
        ran: dict[tuple[str, int], int],
    ) -> tuple:
        """Distinguish unreached checks from skipped branches."""

        text = self._text(bench.name)
        lines = {
            n: times for (name, n), times in ran.items() if name == bench.name
        }
        waiting, skipped = [], []
        for check in checks:
            if lines.get(check.runs) == 0:
                code = self._line(bench.name, check.line).strip()[:100]
                shown = f"{bench.name}:{check.line}: {code}"
                late = unfinished(text, bench.vhdl, check.runs, lines)
                (waiting if late else skipped).append(shown)
        if len(skipped) == len(checks):
            waiting, skipped = skipped, []
        return waiting, skipped

    def _completion(
        self,
        result: Simulation,
        bench: Source,
        together: Together,
        ran: dict[tuple[str, int], int],
    ) -> tuple[str, list[str]]:
        """Use stop conditions and coverage to classify an error-free run."""
        top, run = result.top, result.run
        if result.late:
            return self._timeout(result, bench)
        when = "" if run.end is None else f" at {readable(run.end)}"
        checks = checks_in(self._text(bench.name), bench.vhdl)
        waiting, skipped = self._missed(bench, checks, ran)
        coverage = Coverage(checks, waiting, skipped, bool(ran))
        if run.stopped or (
            result.stop_time and run.end is None and not bench.vhdl
        ):
            return self._stopped(top, when, coverage)
        if waiting:
            never = coverage.unreached()
            return "INCOMPLETE", [
                f"no error in {top}, but {never}\n"
                "It may have waited for something that never came."
            ]
        if not checks:
            return self._indirect(bench, together, top, when)
        return self._passed(top, when, coverage)

    @staticmethod
    def _passed(top, when, coverage):
        out = [f"{top} ran to its end{when} with no errors."]
        if summary := coverage.summary():
            out.append(summary)
        return "PASSED", out

    @staticmethod
    def _timeout(result, bench):
        top = result.top
        finish = "std.env.finish" if bench.vhdl else "$finish"
        return "NOT FINISHED", [
            f"{top} was still running after {result.timeout} seconds, "
            "with no error so far. A clock that never stops keeps a run "
            f"going: end the bench with {finish}, or give a stop_time."
        ]

    @staticmethod
    def _stopped(top, when, coverage):
        """Stop conditions take priority over any individual missed check."""
        out = [f"no error in {top} until the stop_time ended it{when}."]
        if coverage.waiting:
            never = coverage.unreached()
            out.append(never[0].upper() + never[1:])
        return "NOT FINISHED", out

    def _indirect(self, bench, together, top, when):
        out = [f"{top} ran to its end{when} with no errors."]
        others = [
            n
            for n in sorted(together.names)
            if n != bench.name
            and checks_in(self._text(n), Path(n).suffix.lower() in VHDL)
        ]
        if not others:
            return "NO CHECKS", [
                f"{top} ran to its end{when}, but it has no assertion "
                "or error report, so this proves nothing."
            ]
        out.append(
            f"It checks nothing itself, but these do: {', '.join(others[:4])}."
        )
        return "PASSED", out

    def verdict(
        self,
        result: Simulation,
        bench: Source,
        together: Together,
        ran: dict[tuple[str, int], int],
    ) -> tuple[str, str]:
        """Classify the simulation and append warnings and output."""
        run = result.run
        ended = run.only_the_end()
        errors = 0 if ended else run.counts["error"] + run.counts["failure"]
        verdict, out = result.failure(errors, ended) or self._completion(
            result, bench, together, ran
        )
        most = 6 if verdict == "PASSED" else 8
        if ended:
            self._describe_end(out, bench, run)
        self._append_output(run, out, most, errors)
        return verdict, f"{verdict}: " + "\n".join(out)

    @staticmethod
    def _describe_end(out, bench, run):
        finish = "std.env.finish" if bench.vhdl else "$finish"
        out.append(
            "It ended itself with severity failure "
            f'("{run.errors[0].text[:80]}"); {finish} is the clean way.'
        )

    def _append_output(self, run, out, most, errors):
        if run.counts["warning"]:
            out.append(f"It gave {count(run.counts['warning'], 'warning')}.")
        if run.printed and not run.claims:
            out.append(f"It printed:\n{shown_lines(run.printed, most)}")
        if errors > 4 or len(run.printed) > most:
            log_id = self.keep("\n".join(run.log))
            out.append(f'Its whole output: read_output with {{"id": {log_id}}}')
