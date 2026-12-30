"""Exercise source analysis, dependencies and include boundaries."""

import pytest
from conftest import FakeUI
from fixture_hdl import write

from bear_harness.hdl import Hdl, HdlSettings, Index, read_source
from bear_harness.tools import ProjectTools, ToolError


def index(root, files):
    write(root, files)
    out = Index(root)
    out.refresh(ProjectTools(root, None).names())
    return out


DEPENDENCIES = {
    "rtl/pkg.vhd": "package p is end package;",
    "rtl/pkg_body.vhd": "package body p is end package body;",
    "rtl/sub.vhd": (
        "use work.p.all; entity Sub is end; architecture a of sub is begin end;"
    ),
    "old/sub.vhd": "entity sub is end; architecture a of sub is begin end;",
    "rtl/top.vhd": (
        "entity top is end; architecture a of top is "
        "begin u: entity work.SUB; end;"
    ),
    "rtl/other.vhd": '-- uses top\nentity other is end; -- "top"',
    "rtl/tb/top_tb.vhd": (
        "entity top_tb is end; architecture a of top_tb is\n"
        "begin dut: entity work.top; end;"
    ),
    "proj.gen/sub.vhd": "entity sub is end;",
}


def test_a_bench_brings_the_files_it_needs(project):
    found = index(project, DEPENDENCIES)
    assert "proj.gen/sub.vhd" not in found.sources
    ((library, names),) = found.together(["rtl/tb/top_tb.vhd"]).libraries
    assert library == "work" and set(names) == {
        "rtl/pkg.vhd",
        "rtl/pkg_body.vhd",
        "rtl/sub.vhd",
        "rtl/top.vhd",
        "rtl/tb/top_tb.vhd",
    }
    assert (
        found.users(["rtl/sub.vhd"]) == ["rtl/top.vhd"]
        and found.users(["old/sub.vhd"]) == []
    )
    assert found.declaring("TOP_tb").name == "rtl/tb/top_tb.vhd"
    assert found.declaring("p") is None and found.declaring("nope") is None


def test_explicit_declaration_owns_the_nearest_bodies(project):
    found = index(
        project,
        {
            "rtl/top.vhd": "entity top is end; use work.part.all;",
            "rtl/part.vhd": "entity part is end;",
            "rtl/main.vhd": "architecture main of part is begin end;",
            "alt/part.vhd": "entity part is end;",
            "alt/left.vhd": "architecture left of part is begin end;",
            "alt/right.vhd": "architecture right of part is begin end;",
        },
    )
    local = found.together(["rtl/top.vhd"])
    assert local.names == {"rtl/top.vhd", "rtl/part.vhd", "rtl/main.vhd"}
    explicit = found.together(["rtl/top.vhd", "alt/part.vhd"])
    assert explicit.names == {
        "rtl/top.vhd",
        "alt/part.vhd",
        "alt/left.vhd",
        "alt/right.vhd",
    }


def test_libraries_and_included_files(project):
    files = {
        "lib/things.vhd": "package things is end; -- the start\nlibrary ieee;",
        "lib/deep.vhd": "use work.things.all; package deep is end;",
        "tb.vhd": "library my, ieee; use my.deep.all; entity tb is end;",
        "inc/defs.vh": "`define W 4",
        "v/a.v": (
            '`include "defs.vh"\n// `include "gone.vh"\nmodule a; endmodule'
        ),
        "v/tb.sv": "import q::*; module v_tb; a u(); endmodule",
        "v/q.sv": "package q; endpackage",
    }
    found = index(project, files)
    libraries = found.together(["tb.vhd"]).libraries
    assert [name for name, _ in libraries] == ["my", "work"] and libraries[1][
        1
    ] == ["tb.vhd"]
    assert set(libraries[0][1]) == {"lib/deep.vhd", "lib/things.vhd"}
    both = found.together(["v/tb.sv"])
    assert both.folders == ["inc"] and both.libraries[0][1][0] == "v/q.sv"
    assert set(both.libraries[0][1]) == {"v/tb.sv", "v/a.v", "v/q.sv"}
    assert found.users(["inc/defs.vh"]) == ["v/a.v"] and not found.foreign(
        both.names
    )


@pytest.mark.parametrize(
    ("line", "why"),
    [
        ('`include ".env"', "may hold secrets"),
        ('  x `include "../outside.txt"', "outside the project"),
        ('`define F "a.vh"\n`include `F', "a macro names"),
    ],
)
async def test_included_files_cannot_be_used_to_look_elsewhere(
    project, hcomp, line, why
):
    (project.parent / "outside.txt").write_text("private")
    write(project, {".env": "TOKEN=1", "a.v": f"{line}\nmodule a; endmodule"})
    hdl = Hdl(
        HdlSettings(str(hcomp)), ProjectTools(project, FakeUI()), FakeUI(), None
    )
    with pytest.raises(ToolError, match=why):
        await hdl.check()


def test_source_reading():
    text = (
        "configuration c of e is end; package body b is end; "
        "package g is new x; -- entity n is"
    )
    source = read_source("a.vhd", text)
    assert (
        source.units == {"c", "g"}
        and source.parts == {"b"}
        and source.tops == {"c"}
    )
    source = read_source(
        "a.sv", "virtual interface i; module automatic m; interface class k;"
    )
    assert source.units == {"m"} and source.tops == {"m"}
