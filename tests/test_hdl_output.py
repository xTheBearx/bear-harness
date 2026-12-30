"""Interpret diagnostics, coverage and simulation times."""

import pytest

from bear_harness.hdl import (
    Problem,
    Transcript,
    checks_in,
    femto,
    named_in_check,
    readable,
    unclear,
    unfinished,
)


def test_times():
    assert femto("1.5us") == 1_500_000_000 and femto("30 ns") == 30_000_000
    assert [
        readable(femto(x)) for x in ("0 ns", "1500 ps", "70670 ns", "2 sec")
    ] == [
        "0 ns",
        "1.5 ns",
        "70.67 us",
        "2 s",
    ]


def test_missing_libraries_are_set_apart():
    def problem(file, text):
        return Problem(file, 1, 1, True, text)

    found = [
        problem("a.vhd", "library unisim is not found"),
        problem("a.vhd", "bufg is not declared in unisim"),
        problem("a.vhd", "expected ;"),
        problem("b.vhd", "x is not declared"),
        problem(
            "c.v",
            "BUFG is not a module, an interface or a program "
            "that the files declare",
        ),
    ]
    plain, doubt, missing = unclear(found)
    assert [p.text for p in plain] == [
        "expected ;",
        "x is not declared",
    ] and len(doubt) == 3
    assert missing == ["library unisim", "module BUFG"]


def transcript(text):
    run = Transcript(lambda name: femto("1 ns"))
    for line in text.split("\n"):
        run.take(line)
    return run


def test_what_a_run_says():
    run = transcript(
        "../../src/ieee2008/n.vhdl:1:7:@0ms:(assertion warning): "
        'NUMERIC_STD."=": metavalue\n'
        "tb.vhd:5:3:@10ns:(report note): starting\n"
        "tb.vhd:17:7:@30ns:(assertion error): q is 2, expected 1\n"
        "simulation finished @220ns"
    )
    assert [str(e) for e in run.errors] == [
        "30 ns, tb.vhd:17: q is 2, expected 1"
    ]
    assert (
        run.printed == ["starting"]
        and run.library == 1
        and run.end == femto("220 ns")
    )
    run = transcript(
        "ERROR: tb.v:11: n is 2\n"
        "       Time: 30  Scope: tb.u\nERROR: tb.v:12:\n"
        "       Time: 31  Scope: tb\ntb.v:14: $finish called at 50000 (1ps)"
    )
    assert [str(e) for e in run.errors] == [
        "30 ns, tb.v:11: n is 2",
        "31 ns, tb.v:12: the assertion failed",
    ]
    assert (
        run.errors[0].scope == "tb.u"
        and run.end == femto("50 ns")
        and not run.printed
    )


@pytest.mark.parametrize(
    ("line", "claims"),
    [
        ("TEST FAILED", 1),
        ("ERROR: q is 2", 1),
        ("Error in step 3", 1),
        ("mismatch at 4", 1),
        ("0 errors, 0 FAILED", 0),
        ("no errors", 0),
        ("Errors: 0", 0),
        ("PASS", 0),
        ("the ERROR response is expected", 0),
        ("AHB-ERROR-RESP: ok", 0),
    ],
)
def test_printed_failures(line, claims):
    assert len(transcript(line).claims) == claims


def test_a_bench_that_ends_itself_with_a_failure():
    line = "tb.vhd:9:3:@1us:(assertion failure): "
    assert transcript(line + "End of simulation").only_the_end()
    assert transcript(line + "Simulation finished OK").only_the_end()
    assert not transcript(line + "timeout").only_the_end()
    assert not transcript(line + "test finished, FAILED").only_the_end()
    assert not transcript(f"{line}stop\n{line}end of test").only_the_end()


VHDL_BENCH = """architecture a of tb is
  procedure check_equal(a, b : integer) is begin
    if a /= b then
      report "differs" severity error;
    end if;
  end procedure;
begin
  process begin  -- a time limit
    wait for 1 ms;
    report "timeout" severity failure;
  end process;
  process begin
    wait for 1 ns;
    if wide then
      assert q = x"0F" report "assert w = 1" severity error;
    end if;
    wait until done = '1';
    assert (n = 1)
      report "n" severity error;
    check_equal(n, 2);
    assert false report "over" severity note;
    wait;
  end process;
end;
"""


def test_checks_that_never_ran():
    assert [(c.line, c.runs) for c in checks_in(VHDL_BENCH, True)] == [
        (4, 3),
        (15, 15),
        (18, 18),
        (20, 20),
    ]
    stuck = {
        3: 0,
        4: 0,
        9: 1,
        10: 0,
        13: 1,
        14: 1,
        15: 0,
        17: 1,
        18: 0,
        20: 0,
        21: 0,
        22: 0,
    }
    assert not unfinished(VHDL_BENCH, True, 15, stuck)  # only not wanted
    assert all(unfinished(VHDL_BENCH, True, n, stuck) for n in (3, 18, 20))
    ended = stuck | {18: 1, 20: 1, 21: 1, 22: 1}
    assert not unfinished(VHDL_BENCH, True, 3, ended)


def test_verilog_checks_and_guarding_branches():
    bench = (
        "module tb;\n"
        'initial begin #9000; $display("FAIL: timeout"); $fatal; end\n'
        'initial begin\n  @(posedge done);\n  if (n !== 1)\n    $error("n");\n'
        '  assert (n == 1) else $error("m");\n'
        '  if (n > 2) $display("n is high");\n'
        "  $finish;\nend\nendmodule"
    )
    assert [(c.line, c.runs) for c in checks_in(bench, False)] == [
        (6, 5),
        (7, 7),
    ]
    assert unfinished(
        bench, False, 5, {2: 1, 4: 1, 5: 0, 6: 0, 7: 0, 8: 0, 9: 0}
    )


def test_names_in_a_check():
    text = (
        'if A = 1 and b(2) then\n  report "x is y" severity error;\nend if;\n'
    )
    text += (
        "assert unsigned(Q) = to_unsigned(i, 4)\n"
        "  report integer'image(z) severity error;"
    )
    assert named_in_check(text, 2, True) == ["a", "b"]
    assert named_in_check(text, 4, True) == ["q", "i"]
    text = (
        'if (n !== 4\'d3 && u.k)\n  $error("%0d", z);\n'
        "assert (a == b) else $fatal(1, c);"
    )
    assert named_in_check(text, 2, False) == ["n", "u"]
    assert named_in_check(text, 3, False) == ["a", "b"]
