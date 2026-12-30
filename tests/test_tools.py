"""Project file tools, argument validation, search and command output."""

import json
import os
import sys
from pathlib import Path

import pytest
from conftest import FakeUI

from bear_harness.mcp_client import McpTools
from bear_harness.protocol import (
    parse,
)
from bear_harness.tools import (
    ProjectTools,
    ToolError,
    check_args,
    file_filter,
    fit,
    tidy,
)


async def test_edit_shows_diff_and_keeps_crlf(project):
    ui = FakeUI([None])
    await ProjectTools(project, ui).edit_file("a.py", "x = 1", "x = 3")
    assert (project / "a.py").read_bytes() == b"x = 3\r\ny = 2\r\n"
    assert "x = 1" in ui.output and "x = 3" in ui.output


async def test_declined_edit_changes_nothing_and_passes_on_the_reason(project):
    tools = ProjectTools(project, FakeUI(["The user said: use z instead"]))
    with pytest.raises(ToolError, match="use z instead"):
        await tools.write_file("a.py", "gone")
    assert (project / "a.py").read_bytes().startswith(b"x = 1")


async def test_session_approval_covers_edits_but_never_commands(project):
    tools = ProjectTools(project, FakeUI(["always", "no"]))
    await tools.write_file("new/b.txt", "1")
    await tools.write_file("new/b.txt", "2")
    assert (project / "new/b.txt").read_text() == "2\n"
    with pytest.raises(ToolError):
        await tools.run_command("echo hi")


async def test_file_changed_while_deciding_is_not_overwritten(project):
    class SlowUI(FakeUI):
        async def approve(self, *args, **kwargs):
            (project / "a.py").write_text("mine")

    with pytest.raises(ToolError, match="meantime"):
        await ProjectTools(project, SlowUI()).write_file("a.py", "theirs")
    assert (project / "a.py").read_text() == "mine"


async def test_paths_outside_project_and_git_are_refused(project, tmp_path):
    (tmp_path / "secret.txt").write_text("needle")
    os.symlink(tmp_path / "secret.txt", project / "link.txt")
    (project / ".git").mkdir()
    tools = ProjectTools(project, FakeUI([]))
    for path in ("../secret.txt", str(tmp_path / "secret.txt"), "link.txt"):
        with pytest.raises(ToolError, match="outside"):
            await tools.read_file(path)
        with pytest.raises(ToolError, match="outside"):
            await tools.write_file(path, "x")
    with pytest.raises(ToolError, match=r"\.git"):
        await tools.write_file(".git/hooks/pre-commit", "x")
    assert await tools.search_files("needle") == "No matches."


async def test_secret_files_need_approval_and_are_not_searched(project):
    tools = ProjectTools(project, FakeUI(["no", None]))
    assert await tools.search_files("TOKEN") == "No matches."
    with pytest.raises(ToolError):
        await tools.read_file(".env")
    assert "TOKEN=abc" in await tools.read_file(".env")


async def test_command_output_and_timeout_kills_children(project):
    tools = ProjectTools(project, FakeUI([None, None]))
    assert "Exit code 3\nhi" in await tools.run_command("echo hi; exit 3")
    with pytest.raises(ToolError, match="still running"):
        await tools.run_command("(sleep 2; touch late) & wait", timeout=1)
    import asyncio

    await asyncio.sleep(1.5)
    assert not (project / "late").exists()


def test_argument_checks(project):
    tool = next(
        t
        for t in ProjectTools(project, FakeUI()).all()
        if t.name == "read_file"
    )
    for args in (
        {},
        {"path": "a", "x": "1"},
        {"path": 1},
        {"path": "a", "start": True},
    ):
        with pytest.raises(ToolError):
            check_args(tool, args)


async def test_mcp_calls_and_a_broken_server(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMO", str(Path(__file__).with_name("mcp_server.py")))
    config = tmp_path / "mcp.json"
    servers = {
        "broken": {"command": "no-such-program-here"},
        "unset": {"command": "${NOT_SET_ANYWHERE}"},
        "demo": {"command": sys.executable, "args": ["${DEMO}"]},
    }
    config.write_text(json.dumps({"mcpServers": servers}))
    ui = FakeUI([None, None, "The user declined this."])
    async with McpTools(config, tmp_path, ui) as mcp:
        assert set(mcp.tools) == {"mcp:demo:add", "mcp:demo:fail"}
        assert '"a"' in mcp.describe("mcp:demo:add")
        assert await mcp.call("mcp:demo:add", {"a": 2, "b": "3"}) == "sum=5"
        with pytest.raises(ToolError):
            await mcp.call("mcp:demo:fail", {})
        with pytest.raises(ToolError, match="declined"):
            await mcp.call("mcp:demo:add", {"a": 1, "b": 1})
    assert (
        "broken is unavailable" in ui.output and "NOT_SET_ANYWHERE" in ui.output
    )


async def test_edit_with_other_spaces_and_tabs(tmp_path):
    tools = ProjectTools(tmp_path, FakeUI([None] * 9))
    file = tmp_path / "a.vhd"
    file.write_bytes(b"port (\r\n\tclk   : in bit;  \r\n\td : in bit\r\n);\r\n")
    await tools.edit_file(
        "a.vhd",
        "    clk : in bit;\n    d : in bit",
        "    clk : in bit;\n    en : in bit;\n        x",
    )
    # The kept line is untouched, and new lines are indented with tabs like
    # the rest.
    after = (
        b"port (\r\n\tclk   : in bit;  \r\n\ten : in bit;\r\n\t\tx\r\n);\r\n"
    )
    assert file.read_bytes() == after
    file.write_text("if a:\n    b\nif a:\n\tb\n")
    with pytest.raises(ToolError, match="0 times"):  # fits two places
        await tools.edit_file("a.vhd", "if a:\n  b", "c")
    file.write_text("one\n  two = 2\n  three\n")
    with pytest.raises(
        ToolError, match="closest part of the file is:\n  two = 2\n  three"
    ):
        await tools.edit_file("a.vhd", "  two = 2\n  tree", "c")


def test_fit_refuses_unclear_indentation():
    assert (
        fit("  a\n    b\n", "a\nb", "a\nc") is None
    )  # the AI dropped the structure
    # Blank lines that the AI or the page dropped or added.
    text = "import os\n\n\nprint(1)\nx = 1\n"
    for gap in ("\n", "\n\n", "\n\n\n\n\n"):
        old = f"import os{gap}print(1)"
        assert fit(text, old, old + "\nprint(2)") == text.replace(
            "x", "print(2)\nx"
        )
    assert fit(text, "import os\n\nprint(1)", "import os\n\nimport re") == (
        "import os\n\nimport re\nx = 1\n"
    )
    assert fit(text, "import os\n\nx = 1", "y") is None
    assert fit("a\n\n\nb\na\n\n\nb\n", "a\nb", "c") is None  # two places
    assert (
        fit("  a\n    b\n", "\ta\n\t\tb", "\ta\n\t\tc\n\t\t\td")
        == "  a\n    c\n      d\n"
    )


async def test_latin1_files(tmp_path):
    tools = ProjectTools(tmp_path, FakeUI([None]))
    (tmp_path / "z.vhd").write_bytes("-- Z\u00e4hler\nold\n".encode("latin-1"))
    assert "Z\u00e4hler" in await tools.read_file("z.vhd")
    assert "z.vhd\n2: old" in await tools.search_files("old")
    await tools.edit_file("z.vhd", "old", "\u00fc")
    assert (
        tmp_path / "z.vhd"
    ).read_bytes() == "-- Z\u00e4hler\n\u00fc\n".encode("latin-1")
    with pytest.raises(ToolError, match="Latin-1"):
        await tools.edit_file("z.vhd", "\u00fc", "\u2192")
    (tmp_path / "b.bin").write_bytes(b"a\0b")
    with pytest.raises(ToolError, match="not a text file"):
        await tools.read_file("b.bin")


async def test_stopped_command_shows_its_output(tmp_path):
    tools = ProjectTools(tmp_path, FakeUI([None]))
    script = "import time; print('ERROR line 12', flush=True); time.sleep(30)"
    with pytest.raises(ToolError, match="(?s)after 2 seconds.*ERROR line 12"):
        await tools.run_command(f'"{sys.executable}" -c "{script}"', 2)


@pytest.fixture
def sources(project):
    tools = ProjectTools(project, FakeUI())
    (project / "rtl").mkdir()
    (project / "rtl/a.vhd").write_text(
        "one\n  clk <= x;\nthree\nfour\n  CLK  <= y;\nsix\n"
    )
    (project / "rtl/b.v").write_text("clk <= z;\n")
    return tools


async def test_search_with_patterns_files_and_context(sources):
    tools = sources
    find = tools.search_files
    assert (
        await find("clk", files="*.vhd")
        == "rtl/a.vhd\n2:   clk <= x;\n5:   CLK  <= y;"
    )
    around = (
        "rtl/a.vhd\n1- one\n2:   clk <= x;\n3- three\n4- four\n5:   CLK  <= "
        "y;\n6- six"
    )
    assert await find("clk", "rtl", "**/*.vhd", 1) == around
    assert (
        await find("one", "rtl/a.vhd", context=1)
        == "rtl/a.vhd\n1: one\n2-   clk <= x;"
    )


async def test_regex_with_file_extensions_and_json_escapes(sources):
    find = sources.search_files
    assert (
        await find(r"\bclk\s{2}<=", files="*.{v,vhd}", regex=True)
        == "rtl/a.vhd\n5:   CLK  <= y;"
    )
    assert (
        await find("\bclk\b", files="*.v", regex=True)
        == "rtl/b.v\n1: clk <= z;"
    )  # JSON's \b
    with pytest.raises(ToolError, match="not a valid regular expression"):
        await find("(", regex=True)


async def test_file_name_filters_and_result_limits(project, sources):
    tools = sources
    find = tools.search_files
    assert await tools.list_files(files="*.v") == "rtl/b.v"
    (project / "many.txt").write_text("hit\n" * 250)
    assert "50 more matches" in await find("hit")
    assert file_filter("")(Path("x")) and not file_filter("*.v")(Path("a.vhd"))


async def test_a_pattern_that_never_ends_is_stopped(project, monkeypatch):
    monkeypatch.setattr("bear_harness.tools.SEARCH_TIME", 2)
    (project / "a.txt").write_text("a" * 60 + "!\n")
    with pytest.raises(ToolError, match="too long"):
        await ProjectTools(project, FakeUI()).search_files("(a+)+$", regex=True)


def test_arguments_are_understood_as_the_ai_writes_them(project):
    tool = next(
        t for t in ProjectTools(project, None).all() if t.name == "search_files"
    )
    args = {"text": "x", "context": "2", "regex": "true"}
    check_args(tool, args)
    assert args == {"text": "x", "context": 2, "regex": True}
    with pytest.raises(ToolError, match="context must be"):
        check_args(tool, {"text": "x", "context": "few"})
    (call,) = parse(
        '@@tool search_files\n{"text": "clk\\s+<=", "path": "a\\\\b"}\n@@end'
    )
    assert call.args == {"text": "clk\\s+<=", "path": "a\\b"}


def test_output_is_tidied():
    assert tidy("10%\r50%\r100%\r\n\x1b[31mred\x1b[0m\n") == "100%\nred\n"
    assert (
        tidy("a\na\na\nb\nb\n\n\n")
        == "a\n[the line above came 3 times]\nb\nb\n\n\n"
    )


async def test_changes_can_be_undone_and_made_again(project):
    tools = ProjectTools(project, FakeUI([None] * 4))
    (project / "a.txt").write_bytes(b"one\r\n")
    await tools.edit_file("a.txt", "one", "two")
    await tools.edit_file("a.txt", "two", "three")
    await tools.write_file("new/deep/b.txt", "b")
    changes = tools.take_changes()
    assert [c.path.name for c in changes] == [
        "a.txt",
        "b.txt",
    ] and not tools.take_changes()
    assert all(c.expected() for c in changes)
    for c in changes:
        c.switch()
    assert (project / "a.txt").read_bytes() == b"one\r\n" and not (
        project / "new"
    ).exists()
    for c in changes:
        assert c.undone and c.expected()
        c.switch()
    assert (project / "a.txt").read_bytes() == b"three\r\n"
    assert (project / "new/deep/b.txt").read_text() == "b\n"
    (project / "a.txt").write_text("mine")
    assert not changes[0].expected()


@pytest.mark.parametrize(
    "invalid",
    [
        True,
        False,
        "²",
        pytest.param(
            "2" * (sys.get_int_max_str_digits() + 1),
            marks=pytest.mark.skipif(
                not sys.get_int_max_str_digits(),
                reason="Python has no limit on integer input length",
            ),
            id="over-python-digit-limit",
        ),
    ],
)
def test_invalid_counts_always_report_a_tool_error(project, invalid):
    tool = next(
        t for t in ProjectTools(project, None).all() if t.name == "read_file"
    )
    with pytest.raises(ToolError, match="count must be an integer"):
        check_args(tool, {"path": "notes", "count": invalid})


def test_fit_preserves_context_and_converts_new_indentation():
    source = "before\n\tif ready:\n\t\told()\nafter"
    wanted = "    if ready:\n        old()"
    update = "    if ready:\n        if ok:\n            new()"
    assert fit(source, wanted, update) == (
        "before\n\tif ready:\n\t\tif ok:\n\t\t\tnew()\nafter"
    )
    assert fit("\tx\n  x", "x\nx", "y") is None


async def test_search_accepts_legacy_and_named_options(sources):
    positional = await sources.search_files("clk", "rtl", "*.vhd", 1, True)
    named = await sources.search_files(
        "clk", path="rtl", files="*.vhd", context=1, regex=True
    )
    assert positional == named == sources.find("clk", "rtl", "*.vhd", 1, True)
    assert "1- one" in named and "5:   CLK" in named


def test_edit_refuses_conflicting_blank_line_spacing():
    source = "a\n\nb\na\n\n\nb"
    assert fit(source, "a\nb\na\nb", "a\nb") is None


def test_argument_errors_preserve_missing_and_unexpected_keys(project):
    tools = {t.name: t for t in ProjectTools(project, None).all()}
    with pytest.raises(ToolError) as error:
        check_args(tools["edit_file"], {"new": "some text", "offset": 4})
    assert str(error.value) == (
        "edit_file: missing argument path; missing argument old; "
        "unknown argument offset"
    )
