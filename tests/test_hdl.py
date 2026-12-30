"""Simulate and check edits through a scripted compiler and chat."""

import json
import sys

import pytest
from conftest import FakeUI
from fixture_hdl import BENCH, ask, calls, edit, write
from test_units import FakeChat, NoMcp

from bear_harness.agent import Agent
from bear_harness.hdl import HdlSettings, has_server, program_version
from bear_harness.mcp_client import McpTools

TWO = {
    "a.vhd": "entity a is end;\n-- one\n-- two",
    "top.vhd": (
        "entity top is end;\n"
        "architecture x of top is begin u: entity work.a; end;\nBAD_OLD"
    ),
}


async def test_errors_come_with_the_result_of_an_edit(project, hcomp):
    write(project, TWO)
    calls_ = edit("a.vhd", "-- one", "BAD_NEW") + edit("a.vhd", "-- two", "x")
    (sent,), ui = await ask(project, hcomp, [calls_])
    assert "Result 2, edit_file:\na.vhd saved." in sent
    assert "Compile check of what you changed:\n1 error in a.vhd.\n" in sent
    assert "a.vhd:2:1: BAD_NEW is not declared\n    BAD_NEW\n" in sent
    assert "BAD_OLD" not in sent  # it was there before
    assert "Check a.vhd" in ui.output and len(calls(hcomp, "analyze")) == 2


async def test_new_errors_in_other_files_are_told(project, hcomp):
    write(project, TWO | {"free.txt": "1"})
    hidden = edit("top.vhd", "BAD_OLD", "-- fine") + edit(
        "a.vhd", "-- one", "-- 1"
    )
    sent, _ = await ask(
        project, hcomp, [hidden, edit("a.vhd", "entity a", "entity b")]
    )
    assert "No errors in top.vhd, a.vhd." in sent[0]
    assert "No errors in a.vhd." in sent[1]
    assert [c for c in calls(hcomp, "analyze")[-1] if c.endswith("vhd")] == [
        "a.vhd",
        "top.vhd",
    ]


async def test_an_edit_does_not_depend_on_the_check(project, hcomp):
    write(project, TWO | {"defs.vh": "// 1", "notes.txt": "1"})
    (hcomp.parent / "broken").touch()
    (sent,), _ = await ask(project, hcomp, [edit("a.vhd", "-- one", "-- 1")])
    assert (
        "a.vhd saved." in sent
        and "It could not be done. hcomp gave no answer" in sent
    )
    (hcomp.parent / "broken").unlink()
    (sent,), _ = await ask(project, hcomp, [edit("defs.vh", "// 1", "// 2")])
    assert "Nothing to compile in defs.vh: no other file includes it." in sent
    (sent,), _ = await ask(project, hcomp, [edit("notes.txt", "1", "2")])
    assert "Compile check" not in sent
    (sent,), _ = await ask(
        project,
        HdlSettings(str(hcomp), check_edits=False),
        [edit("a.vhd", "-- 1", "BAD")],
    )
    assert "Compile check" not in sent
    (sent,), _ = await ask(
        project, hcomp, [edit("a.vhd", "BAD", "BAD2")], answers=["no"]
    )
    assert "Compile check" not in sent
    (sent,), _ = await ask(
        project, project / "gone", [edit("a.vhd", "BAD", "-- 1")]
    )
    assert "a.vhd saved." in sent and "could not be started" in sent


async def test_check_hdl_needs_no_approval(project, hcomp):
    write(project, TWO | {"x.vhd": "library unisim;\nBAD_X"})
    check = '@@tool check_hdl\n{"files": "%s"}\n@@end'
    sent, _ = await ask(
        project, hcomp, [check % "a.vhd", check % "*.vhd", check % "z*"], ()
    )
    assert "No errors in a.vhd." in sent[0]
    assert "2 errors in a.vhd, top.vhd, x.vhd." not in sent[0]
    assert "top.vhd:3:1: BAD_OLD is not declared" in sent[1]
    assert "Not in the project: library unisim." in sent[1]
    assert "Error: No VHDL or Verilog files fit that." in sent[2]


RUN = '@@tool run_test\n{"top": "tb"}\n@@end'
FAILED = "0\n" + "".join(
    f"tb.vhd:8:5:@{n}ns:(assertion error): q is {n}\n"
    for n in range(10, 100, 10)
)


def says(hcomp, sim, cover=None):
    (hcomp.parent / "sim.txt").write_text(sim)
    if cover:
        lines = "".join(f"DA:{line},{times}\n" for line, times in cover.items())
        (hcomp.parent / "cover.info").write_text(
            f"TN:\nSF:tb.vhd\n{lines}end_of_record\n"
        )


async def simulate(project, hcomp, sim, cover=None):
    says(hcomp, sim, cover)
    return await _run_bench(project, hcomp)


async def _run_bench(project, hcomp, bench=BENCH, run=RUN):
    write(project, {"tb.vhd": bench})
    (sent,), ui = await ask(project, hcomp, [run], [None])
    return sent.partition("\n")[2].rpartition("\n\n")[0], ui


def _signal_history(hcomp):
    when = {"time_text": "10 ns", "since_text": "10 ns", "signal": "tb.q"}
    write_ = {
        "statement": {"file": "rtl/dut.vhd", "line": 4, "text": "q <=  q + 2;"}
    }
    value, was = (
        {"bits": "10", "text": "2"},
        {"value": {"bits": "00", "text": "0"}},
    )
    node = {
        "signal": "tb.q",
        "value": value,
        "since_text": "10 ns",
        "steps_back": 0,
    }
    answer = {
        "at": when | {"value": value, "before": was},
        "nodes": [node | {"write": write_}],
    }
    (hcomp.parent / "chain.json").write_text(json.dumps(answer))


async def test_a_failed_run_in_few_words(project, hcomp):
    _signal_history(hcomp)
    told, ui = await simulate(project, hcomp, FAILED)
    assert told == (
        "FAILED: 9 errors in tb. The first:\n"
        "  10 ns, tb.vhd:8: q is 10\n"
        "  20 ns, tb.vhd:8: q is 20\n"
        "  30 ns, tb.vhd:8: q is 30\n"
        "  40 ns, tb.vhd:8: q is 40\n"
        "  ... and 5 more, the last: 90 ns, tb.vhd:8: q is 90\n"
        'Its whole output: read_output with {"id": 1}\n'
        "What led to the first one:\n"
        "tb.q = 2 (10) since 10 ns, set in rtl/dut.vhd:4: q <= q + 2;\n"
        "  (it changed just then; before that it was 0 (00))"
    )
    assert "Simulate tb?" in ui.output and "Files: tb.vhd" in ui.output
    assert calls(hcomp, "sim")[1][5:7] == ["--stop-time", "10000000fs"]


async def test_a_run_only_passes_if_its_checks_ran(project, hcomp):
    done = (
        "0\ntb.vhd:9:5:@40ns:(report note): done\nsimulation finished @40ns\n"
    )
    told, _ = await simulate(project, hcomp, done, {7: 1, 8: 1, 9: 1})
    assert told.startswith(
        "PASSED: tb ran to its end at 40 ns with no errors.\nIts check ran."
    )
    told, ui = await simulate(project, hcomp, "0\n", {7: 1, 8: 0, 9: 0})
    assert told.startswith(
        "INCOMPLETE: no error in tb, but its checks never ran:\n  tb.vhd:8:"
    )
    assert "Simulate tb" in ui.output and "passed" not in ui.output
    says(hcomp, "0\n")
    told, _ = await _run_bench(
        project, hcomp, bench=BENCH.replace("assert", "-- assert")
    )
    assert told.startswith("NO CHECKS: tb ran to its end, but")
    told, _ = await simulate(
        project, hcomp, "0\nsimulation stopped by --stop-time @5ns\n"
    )
    assert told.startswith(
        "NOT FINISHED: no error in tb until the stop_time ended it at 5 ns."
    )


async def test_error_output_and_unsupported_simulation(project, hcomp):
    told, _ = await simulate(project, hcomp, "0\nTEST FAILED\n", {8: 1})
    assert told.startswith(
        "FAILED: tb reported no error, but printed:\n  TEST FAILED"
    )
    told, _ = await simulate(project, hcomp, "3\nhcomp: not supported: this\n")
    assert told.startswith(
        "NOT RUN: hcomp cannot simulate tb: not supported: this."
    )
    lacks = "3\nhcomp: not supported: the object ch is not elaborated here\n"
    told, _ = await simulate(project, hcomp, lacks)
    assert (
        "If ch is a parameter of a procedure" in told
        and "copy it to a variable" in told
    )
    told, _ = await simulate(
        project, hcomp, "1\nghdl:error: index out of bounds\n"
    )
    assert told == "FAILED: the run of tb broke off: index out of bounds"
    hang = '@@tool run_test\n{"top": "tb", "timeout": 1}\n@@end'
    says(hcomp, "hang\n")
    told, _ = await _run_bench(project, hcomp, run=hang)
    assert told.startswith("NOT FINISHED: tb was still running after 1 seconds")


async def test_diagnostics_take_priority_over_exit_status(project, hcomp):
    exit_status = "3\nhcomp: not supported: feature\n"
    claim = "TEST FAILED\n"
    reported = "tb.vhd:8:5:@30ns:(assertion error): q is wrong\n"
    told, _ = await simulate(project, hcomp, exit_status + claim + reported)
    assert told.startswith("FAILED: 1 error in tb. The first:")
    told, _ = await simulate(project, hcomp, exit_status + claim)
    assert told == "FAILED: tb reported no error, but printed:\n  TEST FAILED"
    told, _ = await simulate(project, hcomp, "3\n")
    assert told == "FAILED: the run of tb ended with exit code 3."


async def test_end_marker_is_not_a_failed_assertion(project, hcomp):
    output = (
        "1\ntb.vhd:9:3:@1us:(assertion failure): End of simulation\n"
        "ghdl:error: assertion failed\n"
    )
    told, _ = await simulate(project, hcomp, output, {8: 1})
    assert told.startswith("PASSED: tb ran to its end with no errors.")
    assert 'severity failure ("End of simulation")' in told
    assert "std.env.finish" in told


async def test_stop_time_reports_unreached_checks(project, hcomp):
    output = "0\nsimulation stopped by --stop-time @10ns\n"
    told, _ = await simulate(project, hcomp, output, {7: 1, 8: 0, 9: 0})
    assert told.startswith(
        "NOT FINISHED: no error in tb until the stop_time ended it at 10 ns."
        "\nIts checks never ran:\n  tb.vhd:8:"
    )


async def test_what_a_run_is_given(project, hcomp):
    args = (
        "@@tool run_test\n"
        '{"top": "TB", "stop_time": "10 us", "generics": "WIDTH=4"}\n'
        "@@end"
    )
    says(hcomp, "0\n")
    await _run_bench(project, hcomp, run=args)
    (sim,) = calls(hcomp, "sim")
    assert sim[:9] == [
        "sim",
        "--std",
        "08",
        "--top",
        "TB",
        "--stop-time",
        "10us",
        "-g",
        "WIDTH=4",
    ]


async def test_invalid_run_arguments_and_compile_errors(project, hcomp):
    write(project, {"tb.vhd": BENCH})
    for bad, why in (
        (
            '"top": "x"',
            "No entity or module is named x. Test benches here: tb.",
        ),
        (
            '"top": "tb", "generics": "DEPTH=4"',
            "no generic or parameter named DEPTH",
        ),
        ('"top": "tb", "stop_time": "10"', "a time with its unit"),
    ):
        (sent,), _ = await ask(
            project, hcomp, [f"@@tool run_test\n{{{bad}}}\n@@end"], ()
        )
        assert why in sent
    write(project, {"tb.vhd": BENCH + "BAD"})
    (sent,), _ = await ask(project, hcomp, [RUN], ())
    assert (
        "NOT RUN: 1 error in the files of tb.\ntb.vhd:12:1: BAD is not declared"
        in sent
    )


async def test_a_run_that_can_write_files_always_asks(project, hcomp):
    write(project, {"tb.vhd": BENCH})
    says(hcomp, "0\n", {8: 1})
    sent, ui = await ask(project, hcomp, [RUN, RUN], ["always"])
    assert len(sent) == 2 and ui.output.count("Simulate tb?") == 1
    write(
        project,
        {
            "tb.vhd": BENCH.replace(
                "begin\n  process", "file f : text\n  is out;begin\n"
            )
        },
    )
    _, ui = await ask(project, hcomp, [RUN, RUN], [None, None])
    assert (
        ui.output.count(
            "It opens files itself and can write them:\ntb.vhd:5: file f"
        )
        == 2
    )


async def test_linking(project, hcomp, tmp_path):
    assert HdlSettings.load() == HdlSettings() and not HdlSettings.load().hcomp
    HdlSettings(str(hcomp), "93", False).save()
    assert HdlSettings.load() == HdlSettings(str(hcomp), "93", False)
    HdlSettings.file().write_text('{"hcomp": 5, "standard": "77", "new": 1}')
    assert HdlSettings.load() == HdlSettings()
    assert program_version(str(hcomp)) == "hdl-compile 0.0.0 (fake)"
    other = tmp_path / "other"
    other.write_text("")
    for bad in ("hcomp", str(tmp_path / "gone"), str(other), sys.executable):
        with pytest.raises(ValueError):
            program_version(bad)
    assert not has_server(str(hcomp))
    (hcomp.parent / "server").touch()
    assert has_server(str(hcomp))
    async with McpTools(
        tmp_path / "none.json", project, FakeUI(), str(hcomp)
    ) as mcp:
        assert (
            set(mcp.tools) == {"mcp:hcomp:add", "mcp:hcomp:fail"}
            and mcp.connected == 1
        )


def test_only_a_linked_program_is_offered(project, hcomp):
    assert (
        "check_hdl" not in Agent(FakeChat([]), NoMcp(), project, FakeUI()).tools
    )
    agent = Agent(
        FakeChat([]), NoMcp(), project, FakeUI(), HdlSettings(str(hcomp))
    )
    assert "- check_hdl:" in agent._tool_list(
        4000
    ) and "- run_test:" in agent._tool_list(4000)
