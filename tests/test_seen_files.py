"""Agents must not replace text that they have not seen."""

import pytest
from conftest import FakeUI

from bear_harness.seen_files import SeenFiles
from bear_harness.tools import ProjectTools, ToolError

LATER = "x = 1\ny = 2\nz = 3\n"


@pytest.fixture
def pair(project):
    """Two agents in one project. Every question is allowed."""
    writers = {}
    return [
        ProjectTools(project, FakeUI([None] * 9), SeenFiles(writers))
        for _ in range(2)
    ]


async def test_file_changed_after_reading_is_not_replaced(project, pair):
    one, _ = pair
    await one.read_file("a.py")
    (project / "a.py").write_text(LATER)  # by the user, in the editor
    with pytest.raises(ToolError, match="Read it again"):
        await one.write_file("a.py", "x = 9")
    assert (project / "a.py").read_text() == LATER
    assert not one.ui.log and not one.take_changes()

    await one.read_file("a.py")
    await one.write_file("a.py", "x = 9")
    await one.write_file("a.py", "x = 10")  # its own text is known
    assert (project / "a.py").read_bytes() == b"x = 10\n"


async def test_work_of_another_agent_must_be_read_first(project, pair):
    one, other = pair
    await other.edit_file("a.py", "x = 1", "x = 5")
    with pytest.raises(ToolError, match="Read it again"):
        await one.write_file("a.py", "x = 9")
    await one.read_file("a.py")
    await one.write_file("a.py", "x = 9")
    with pytest.raises(ToolError, match="Read it again"):
        await other.write_file("a.py", "x = 5")


async def test_exact_edits_keep_the_work_of_both(project, pair):
    one, other = pair
    await one.read_file("a.py")
    await other.read_file("a.py")
    await one.edit_file("a.py", "x = 1", "x = 5")
    await other.edit_file("a.py", "y = 2", "y = 6")
    assert (project / "a.py").read_bytes() == b"x = 5\r\ny = 6\r\n"
    # The second agent changed its line, but never saw the other one.
    with pytest.raises(ToolError, match="Read it again"):
        await other.write_file("a.py", "y = 7")


async def test_a_small_edit_does_not_count_as_reading(project, pair):
    one, other = pair
    await one.edit_file("a.py", "x = 1", "x = 5")
    await other.edit_file("a.py", "y = 2", "y = 6")
    with pytest.raises(ToolError, match="Read it again"):
        await other.write_file("a.py", "y = 7")


async def test_undo_by_the_user_counts_as_a_change(project, pair):
    one, _ = pair
    await one.write_file("a.py", "x = 9")
    (change,) = one.take_changes()
    change.switch()
    with pytest.raises(ToolError, match="Read it again"):
        await one.write_file("a.py", "x = 10")


async def test_line_endings_alone_do_not_matter(project, pair):
    one, _ = pair
    await one.read_file("a.py")
    (project / "a.py").write_bytes(b"x = 1\ny = 2\n")
    await one.write_file("a.py", "x = 9")
    assert (project / "a.py").read_text() == "x = 9\n"
