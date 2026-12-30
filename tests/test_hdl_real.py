"""Exercise actual hcomp compilation, trace replay and coverage."""

import os

import pytest
from fixture_hdl import BENCH, ask, edit, write

real = pytest.mark.skipif(
    not os.environ.get("HCOMP"), reason="HCOMP is not set"
)
COUNTER = """\
library ieee; use ieee.std_logic_1164.all; use ieee.numeric_std.all;
entity counter is
  port (clk, rst : in std_logic; q : out unsigned(3 downto 0));
end entity;
architecture rtl of counter is
  signal count : unsigned(3 downto 0);
begin
  process (clk) begin
    if rising_edge(clk) then
      if rst = '1' then count <= (others => '0');
      else
        count <= count + 2;
      end if;
    end if;
  end process;
  q <= count;
end architecture;
"""
COUNTER_BENCH = """\
library ieee; use ieee.std_logic_1164.all; use ieee.numeric_std.all;
entity counter_tb is end entity;
architecture sim of counter_tb is
  signal clk : std_logic := '0'; signal rst : std_logic := '1';\
 signal q : unsigned(3 downto 0);
begin
  dut : entity work.counter port map (clk, rst, q);
  clk <= not clk after 5 ns;
  process begin
    wait for 22 ns; rst <= '0';
    for i in 1 to 3 loop
      wait until falling_edge(clk);
      assert q = i report "q is " & integer'image(to_integer(q)) severity error;
    end loop;
    std.env.finish;
  end process;
end architecture;
"""
VERILOG = {
    "count.v": (
        "module count(input clk, output reg [3:0] n);\n"
        "  initial n = 0;\n"
        "  always @(posedge clk) n <= n + 2;\nendmodule\n"
    ),
    "count_tb.v": (
        "`timescale 1ns/1ps\nmodule count_tb;\n"
        "  reg clk = 0; wire [3:0] n;\n"
        "  count dut(clk, n);\n  always #5 clk = ~clk;\n"
        "  initial begin\n    #12;\n"
        '    if (n !== 1)\n      $error("n is %0d", n);\n'
        "    $finish;\n  end\nendmodule\n"
    ),
}


async def real_run(project, top):
    run = f'@@tool run_test\n{{"top": "{top}"}}\n@@end'
    (sent,), _ = await ask(project, os.environ["HCOMP"], [run], [None])
    return sent


@real
async def test_real_vhdl(project):
    write(
        project,
        {"rtl/counter.vhd": COUNTER, "tb/counter_tb.vhd": COUNTER_BENCH},
    )
    sent = await real_run(project, "counter_tb")
    assert (
        "FAILED: 3 errors in counter_tb. The first:\n"
        "  30 ns, tb/counter_tb.vhd:12: q is 2" in sent
    )
    assert "rtl/counter.vhd:12: count <= count + 2;" in sent
    fix = edit("rtl/counter.vhd", "count + 2", "count + 1")
    sent, _ = await ask(project, os.environ["HCOMP"], [fix])
    assert "No errors in rtl/counter.vhd." in sent[0]
    sent = await real_run(project, "counter_tb")
    assert (
        "PASSED: counter_tb ran to its end at 50 ns with no errors.\n"
        "Its check ran." in sent
    )
    broken = edit("rtl/counter.vhd", "count + 1", "cont + 1")
    sent, _ = await ask(project, os.environ["HCOMP"], [broken])
    assert "rtl/counter.vhd:12:18: cont is not declared" in sent[0]


@real
async def test_real_verilog(project):
    write(project, VERILOG)
    sent = await real_run(project, "count_tb")
    assert (
        "FAILED: 1 error in count_tb. The first:\n  12 ns, count_tb.v:9: n is 2"
        in sent
    )
    assert (
        "count_tb.n = 2 (0010) since 5 ns, set in count.v:3: n <= n + 2;"
        in sent
    )


@real
async def test_real_bench_that_waits_for_ever(project):
    write(
        project,
        {
            "tb.vhd": BENCH.replace(
                "begin\n  p",
                "  signal done : bit; signal q : integer := 1;\nbegin\n  p",
                1,
            )
        },
    )
    assert (
        "INCOMPLETE: no error in tb, but its checks never ran:"
        in await real_run(project, "tb")
    )
