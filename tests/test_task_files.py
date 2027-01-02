"""Which files a task claims, and when two tasks claim the same ones."""

import pytest

from bear_harness.task_files import LONGEST_CLAIM, all_clashes, claim, shared
from bear_harness.task_store import Task
from bear_harness.tools import ProjectTools, ToolError


@pytest.fixture
def resolve(tmp_path):
    return ProjectTools(tmp_path, None)._resolve


def test_paths_are_kept_from_the_project_folder(resolve, tmp_path):
    named = f"./src/a.vhd, `docs/`\n{tmp_path / 'b.vhd'}, src/a.vhd,, "
    assert claim(named, resolve) == "src/a.vhd, docs, b.vhd"
    assert claim("", resolve) == ""
    with pytest.raises(ToolError, match="outside the project"):
        claim("../other", resolve)
    with pytest.raises(ToolError, match="name folders"):
        claim("x" * 200 + "/" + "/".join(["y" * 200] * 5), resolve)
    assert LONGEST_CLAIM == 1000


@pytest.mark.parametrize(
    "one, other, same",
    [
        ("a.vhd", "a.vhd", ["a.vhd"]),
        ("src", "src/a.vhd, src/b.vhd", ["src/a.vhd", "src/b.vhd"]),
        ("src/a.vhd", "src", ["src/a.vhd"]),
        (".", "a.vhd", ["a.vhd"]),
        ("src/a", "src/ab", []),
        ("", "a.vhd", []),
    ],
)
def test_a_folder_claims_what_is_in_it(one, other, same):
    assert shared(one, other) == same


def test_only_tasks_at_work_are_compared():
    tasks = [
        Task("boss", "", "one", "taken", files="src", id=1),
        Task("chief", "", "two", "taken", files="src/a.vhd", id=2),
        Task("boss", "", "two", "done", files="src", id=3),
        Task("boss", "", "", "free", files="src", id=4),
    ]
    assert all_clashes(tasks) == {1: [2], 2: [1]}
