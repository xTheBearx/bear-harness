"""The task list of a lead: who may do what, and when a task is free again."""

import sqlite3

import pytest
from test_messages import Backend
from test_messages import post as post

from bear_harness.hierarchy import Place
from bear_harness.mail_book import Member
from bear_harness.mail_store import FROM_USER, store_file
from bear_harness.post import Post
from bear_harness.rules import Rules
from bear_harness.task_desk import LONGEST_TASK, MOST
from bear_harness.tools import ToolError

PLACES = {
    "boss": Place(),
    "builder": Place(lead="boss"),
    "tester": Place(lead="boss"),
    "writer": Place(),
}


def arrange(post, closed=(), **places):
    post.set_team(
        [
            Member(n, "", "t", None if n in closed else n, p)
            for n, p in (PLACES | places).items()
        ]
    )


@pytest.fixture
def desk(post):
    arrange(post)
    post.tasks.add_own("boss", "Write the\nreceiver")
    post.tasks.add("boss", "Test it")
    return post.tasks


def now(desk):
    return [(t.id, t.agent, t.state) for t in desk.tasks.values()]


def test_from_free_to_done(desk):
    assert "1: Write the receiver (free)" in desk.read("builder")
    assert "You have task 1" in desk.set_state("builder", 1, "take", "")
    assert "builder has it" in desk.read("tester")
    assert "you have it" in desk.read("builder")
    with pytest.raises(ToolError, match="builder has task 1"):
        desk.set_state("tester", 1, "take", "")
    with pytest.raises(ToolError, match="Finish task 1 first"):
        desk.set_state("builder", 2, "take", "")
    told = desk.set_state("builder", 1, "done", "It\nworks")
    assert "take the next one:\n- 2: Test it (free)" in told
    assert desk.tasks[1].result == "It works"
    (note,) = desk.post.notes_for("boss")
    assert note.sender == "builder" and "What came of it: It works" in note.text
    assert not desk.post._due("boss")
    assert "The list of boss, 1 done:\n- 2" in desk.read("tester")
    with pytest.raises(ToolError, match="done already"):
        desk.set_state("tester", 1, "take", "")
    assert "No other" in desk.set_state("tester", 2, "done", "")


def test_who_has_no_part_in_it(desk):
    with pytest.raises(ToolError, match="so no list"):
        desk.read("writer")
    with pytest.raises(ToolError, match="no task 1 on your lists"):
        desk.set_state("writer", 1, "take", "")
    with pytest.raises(ToolError, match="Only a lead"):
        desk.add_own("builder", "Mine")
    with pytest.raises(ToolError, match="take, done or free"):
        desk.set_state("builder", 1, "delete", "")


def test_what_cannot_be_added(desk):
    for text in ("  ", "x" * (LONGEST_TASK + 1)):
        with pytest.raises(ToolError, match="Describe the task"):
            desk.add("boss", text)
    for _ in range(MOST - 2):
        desk.add("boss", "More")
    with pytest.raises(ToolError, match="open tasks"):
        desk.add("boss", "Too many")
    assert "and 30 more" in desk.read("boss")


@pytest.mark.parametrize("who", ["You", "boss", ""])
def test_free_again_when_its_agent_stops(desk, who):
    desk.set_state("builder", 1, "take", "")
    desk.post.broke("builder", "No connection", who)
    assert now(desk) == [(1, "", "free"), (2, "", "free")]


def test_free_again_when_its_agent_is_elsewhere(desk):
    desk.set_state("builder", 1, "take", "")
    desk.post.send("builder", "tester", "Which port?")
    desk.post.finished("builder", "I wait for an answer")
    assert now(desk)[0] == (1, "builder", "taken")
    arrange(desk.post, closed=["builder"])
    assert now(desk)[0] == (1, "", "free")
    arrange(desk.post)
    desk.set_state("builder", 1, "take", "")
    arrange(desk.post, builder=Place())
    assert now(desk)[0] == (1, "", "free")


def test_free_again_when_its_agent_just_ends(desk):
    desk.set_state("builder", 1, "take", "")
    desk.post.finished("builder", "I did not get far")
    assert now(desk)[0] == (1, "", "free")
    # It may still have done it, and says so later.
    desk.set_state("builder", 1, "done", "")
    assert now(desk)[0] == (1, "builder", "done")


def test_task_goes_along_with_the_work(desk):
    desk.set_state("builder", 1, "take", "")
    desk.post.hand_over("builder", "tester", "Yours")
    desk.post.finished("builder", "")
    assert now(desk)[0] == (1, "tester", "taken")
    desk.post.hand_over("tester", "writer", "It is not in this room")
    desk.post.finished("tester", "")
    assert now(desk)[0] == (1, "", "free")


def test_given_back(desk):
    desk.set_state("builder", 1, "take", "")
    with pytest.raises(ToolError, match="do not have task 1"):
        desk.set_state("tester", 1, "free", "")
    desk.set_state("boss", 1, "free", "")  # its lead may do that
    desk.set_state("builder", 1, "take", "")
    assert "free again" in desk.set_state("builder", 1, "free", "")


def test_kept_for_the_next_start(desk, tmp_path):
    desk.set_state("builder", 1, "take", "")
    desk.set_state("tester", 2, "done", "Good")
    desk.post.stop()
    new = Post(Backend())
    new.start()
    new.set_project(tmp_path)
    assert now(new.tasks) == [(1, "", "free"), (2, "tester", "done")]
    new.set_project(tmp_path / "other")
    assert not new.tasks.tasks
    new.stop()
    desk.post.start()


def test_saving_switched_off_and_on(desk, tmp_path):
    for save in (False, True):
        desk.post.set_rules(Rules(save=save))
        assert len(desk._store.tasks(desk.post.project)) == 2
    desk.remove(1)
    assert [t.id for t in desk._store.tasks(desk.post.project)] == [2]


def test_names_and_agents_that_go(desk):
    desk.set_state("builder", 1, "take", "")
    desk.rename("builder", "smith")
    desk.rename("boss", "chief")
    assert (desk.tasks[1].lead, desk.tasks[1].agent) == ("chief", "smith")
    desk.forget("smith")
    assert now(desk) == [(1, "", "free"), (2, "", "free")]
    desk.forget("chief")
    assert not desk.tasks


def test_the_user_asks_them_to_start(desk):
    desk.set_for_user(2, "done")
    desk.start_work("boss")
    asked = list(desk.post.mail.values())
    assert [(m.receiver, m.kind) for m in asked] == [("builder", FROM_USER)]
    assert "list of boss" in asked[0].text
    desk.set_for_user(2, "free")
    desk.set_state("builder", 1, "take", "")
    desk.start_work("boss")
    assert list(desk.post.mail.values())[-1].receiver == "tester"


def notes(post, name):
    return [m.text for m in post.notes_for(name)]


def test_same_files_are_told_to_the_agent_and_its_lead(desk):
    desk.set_state("builder", 1, "take", "src/rx.vhd, docs")
    assert notes(desk.post, "boss") == []
    told = desk.set_state("tester", 2, "take", "src")
    assert "builder has task 1, which names the same files: src/rx.vhd" in told
    (note,) = notes(desk.post, "boss")
    assert "tester took task 2, and builder has task 1" in note
    assert not desk.post._due("boss")  # it starts no turn
    assert "[files: src] (you have it)" in desk.read("tester")
    # Taking it again with the same files says nothing new.
    assert "names the same" not in desk.set_state("tester", 2, "take", "")
    assert len(notes(desk.post, "boss")) == 1
    told = desk.set_state("tester", 2, "take", "test")
    assert "names the same" not in told and desk.tasks[2].files == "test"


def test_files_of_tasks_that_nobody_has_do_not_count(desk):
    desk.add("boss", "Third", "src/rx.vhd")
    desk.set_state("builder", 1, "take", "src/rx.vhd")
    desk.set_state("builder", 1, "done", "")
    told = desk.set_state("tester", 3, "take", "")
    assert "names the same" not in told
    assert desk.tasks[3].files == "src/rx.vhd"  # as its lead wrote it


def test_list_of_an_earlier_version_gets_files(tmp_path):
    store_file().parent.mkdir(parents=True, exist_ok=True)
    data = sqlite3.connect(store_file())
    data.executescript(
        "CREATE TABLE task (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "project TEXT, lead TEXT, text TEXT, agent TEXT, state TEXT, "
        "result TEXT, at REAL);"
    )
    data.execute(
        "INSERT INTO task VALUES (4, ?, 'boss', 'Old', '', 'free', '', 9e9)",
        (str(tmp_path),),
    )
    data.commit()
    data.close()
    post = Post(Backend())
    for _ in range(2):  # the second start finds the new column
        post.start()
        post.project = ""
        post.set_project(tmp_path)
        arrange(post)
        assert post.tasks.tasks[4].text == "Old"
        post.stop()
    assert not post.backend.failed
