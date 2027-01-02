"""A copy of a project: made, kept up to date, brought in and thrown away."""

import os
import subprocess
import threading

import pytest

from bear_harness import copy_making, tools
from bear_harness.copy_files import shown_size
from bear_harness.copy_merge import CLASH, MERGED, ODD, READY, Answer
from bear_harness.copy_shelf import CHOSEN, Shelf, new_id
from bear_harness.git_process import GitError
from bear_harness.sites import copies_home, home
from bear_harness.tools import ToolError

LINES = "".join(f"line {n}\n" for n in range(1, 10))


def git(folder, *args):
    done = subprocess.run(
        ["git", *args], cwd=folder, capture_output=True, text=True, check=True
    )
    return done.stdout


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text if isinstance(text, bytes) else text.encode())


@pytest.fixture
def repo(tmp_path):
    """A repository with a commit, and work that is not committed."""
    root = tmp_path / "proj"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "me@example.invalid")
    git(root, "config", "user.name", "Me")
    write(root / "a.py", LINES)
    write(root / "b.py", "b\n")
    write(root / ".gitignore", "*.log\nbuild/\n.env\n")
    write(root / "kept.log", "Git knows this one\n")
    git(root, "add", ".")
    git(root, "add", "-f", "kept.log")
    git(root, "commit", "-qm", "first")
    write(root / "a.py", LINES + "mine\n")
    write(root / "new/n.py", "n\n")
    write(root / "build/out.o", "result")
    return root


@pytest.fixture
def shelf(repo):
    return Shelf(repo)


@pytest.fixture
def copy(shelf):
    return shelf.get("coder-1", "coder")


def state_of(root):
    """Everything in a repository that making a copy must not change."""
    files = {
        str(p.relative_to(root)): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file()
    }
    return files, git(root, "status", "--short"), git(root, "stash", "list")


def by_name(copy):
    return {i.name: i for i in copy.review()}


def test_a_copy_holds_what_is_not_committed_too(repo, shelf):
    git(repo, "stash", "push", "-q", "--", "a.py")
    git(repo, "stash", "apply", "-q")
    before = state_of(repo)
    copy = shelf.get("coder-1", "coder")
    assert state_of(repo) == before
    root = copy.root
    assert (root / "a.py").read_text() == LINES + "mine\n"
    assert (root / "new/n.py").exists() and (root / "kept.log").exists()
    assert not (root / "build").exists()
    # It is a repository of its own, which looks the same.
    assert git(root, "status", "--short") == before[1]
    assert git(root, "branch", "--show-current") == "main\n"
    assert git(root, "config", "user.name") == "Me\n"
    assert git(root, "stash", "list") == ""
    assert copy.review() == [] and copy.changed() == []


def test_git_in_the_copy_changes_nothing_in_the_project(repo, copy):
    before = state_of(repo)
    write(copy.root / "a.py", "other\n")
    git(copy.root, "commit", "-qam", "in the copy")
    git(copy.root, "branch", "extra")
    git(copy.root, "reset", "-q", "--hard")
    assert state_of(repo) == before
    assert git(repo, "branch", "--list", "extra") == ""
    assert [i.name for i in copy.review()] == ["a.py"]


def test_copies_are_not_among_the_settings(repo, copy):
    assert copy.folder.is_relative_to(copies_home())
    assert not copy.folder.resolve().is_relative_to(home().resolve())
    if os.name != "nt":
        assert copies_home().stat().st_mode & 0o077 == 0


def test_a_project_without_git_has_copies_too(tmp_path):
    root = tmp_path / "plain"
    write(root / "x.txt", b"one\r\ntwo\n")
    write(root / "node_modules/big.js", "x")
    copy = Shelf(root).get("c-1", "coder")
    assert (copy.root / "x.txt").read_bytes() == b"one\r\ntwo\n"
    assert not (copy.root / "node_modules").exists()
    assert not (copy.root / ".git").exists() and not (root / ".git").exists()
    write(copy.root / "x.txt", b"one\r\nthree\n")
    copy.bring(copy.review(), {})
    assert (root / "x.txt").read_bytes() == b"one\r\nthree\n"


def test_a_repository_without_a_commit(tmp_path):
    root = tmp_path / "young"
    write(root / "x.txt", "x\n")
    git(root, "init", "-q", "-b", "start")
    copy = Shelf(root).get("c-1", "coder")
    assert (copy.root / "x.txt").exists()
    assert git(copy.root, "branch", "--show-current") == "start\n"


def test_a_detached_head_stays_one(repo, shelf):
    git(repo, "checkout", "-q", "--detach")
    copy = shelf.get("c-1", "coder")
    assert git(copy.root, "branch", "--show-current") == ""
    assert git(copy.root, "rev-parse", "HEAD") == git(repo, "rev-parse", "HEAD")


def test_bytes_stay_what_they_are(repo, shelf):
    write(repo / ".gitattributes", "* text=auto eol=crlf\n*.dat filter=none\n")
    write(repo / "mixed.txt", b"a\r\nb\nc\r\n")
    write(repo / "[x] \xe4.py", b"\xff\x00\x01")
    write(repo / "run.sh", "#!/bin/sh\n")
    (repo / "run.sh").chmod(0o755)
    root = shelf.get("c-1", "coder").root
    for name in ("mixed.txt", "[x] \xe4.py"):
        assert (root / name).read_bytes() == (repo / name).read_bytes()
    assert os.access(root / "run.sh", os.X_OK)


def test_a_folder_in_a_larger_repository(repo):
    """The rest of the repository is there as well, for what needs it."""
    write(repo / "outside.txt", "not known to Git\n")
    copy = Shelf(repo / "new").get("c-1", "coder")
    assert copy.root.name == "new" and (copy.root / "n.py").exists()
    assert (copy.files / "a.py").read_text() == LINES + "mine\n"
    assert not (copy.files / "outside.txt").exists()
    write(copy.root / "n.py", "changed\n")
    write(copy.files / "b.py", "outside of the project folder\n")
    assert list(by_name(copy)) == ["n.py"]
    assert copy.changed() == ["b.py", "new/n.py"]
    copy.bring(copy.review(), {})
    assert (repo / "new/n.py").read_text() == "changed\n"
    assert (repo / "b.py").read_text() == "b\n"


def test_an_inner_repository_is_named(repo, shelf):
    inner = repo / "inner"
    write(inner / "i.txt", "i\n")
    git(inner, "init", "-q")
    git(inner, "config", "user.email", "me@example.invalid")
    git(inner, "config", "user.name", "Me")
    git(inner, "add", ".")
    git(inner, "commit", "-qm", "inner")
    copy = shelf.get("c-1", "coder")
    assert copy.about.missing == ["inner"]
    assert copy.review() == [] and copy.update().names == []


def test_no_copy_without_room(shelf, monkeypatch):
    usage = type("Usage", (), {"free": 1000})
    monkeypatch.setattr(copy_making.shutil, "disk_usage", lambda _: usage)
    with pytest.raises(ToolError, match="only 1 KB are free"):
        shelf.get("c-1", "coder")
    assert list(shelf.folder.iterdir()) == []


def test_a_copy_that_is_stopped_half_way_leaves_nothing(shelf):
    shelf.close()
    with pytest.raises(ToolError, match="cancelled"):
        shelf.get("c-1", "coder")
    assert list(shelf.folder.iterdir()) == [] and shelf.copies == {}


def test_a_crash_leaves_no_half_copy(repo, shelf, copy):
    write(shelf.folder / "c-2.part" / "files" / "x", "half made")
    write(shelf.folder / "c-3.gone" / "files" / "x", "half removed")
    write(shelf.folder / "odd" / "about.json", "no text")
    write(copy.shots.store / "index-copy.lock", "")
    write(copy.root / "a.py", "work\n")
    again = Shelf(repo)
    again.open()
    assert sorted(p.name for p in again.folder.iterdir()) == ["coder-1", "odd"]
    assert again.broken == [again.folder / "odd"]
    info = again.info(again.copies["coder-1"], True)
    assert info.agent == "coder" and info.changed == ("a.py",) and info.size


def test_two_at_once_get_the_same_copy(shelf):
    found = []
    work = [
        threading.Thread(target=lambda: found.append(shelf.get("c", "coder")))
        for _ in range(3)
    ]
    for one in work:
        one.start()
    for one in work:
        one.join()
    assert len(found) == 3 and all(c is found[0] for c in found)


def test_names_for_copies():
    assert new_id("My Coder!").startswith("my-coder--")
    assert new_id("a") != new_id("a")
    assert shown_size(999) == "999 bytes" and shown_size(2_500_000) == "2 MB"


def test_news_of_the_project_come_into_the_copy(repo, copy):
    write(copy.root / "a.py", LINES.replace("line 9", "nine") + "mine\n")
    write(repo / "a.py", LINES.replace("line 1", "one") + "mine\n")
    write(repo / "c.py", "c\n")
    (repo / "b.py").unlink()
    news = copy.update()
    assert sorted(news.names) == ["a.py", "b.py", "c.py"]
    assert news.clashes == []
    both = LINES.replace("line 1", "one").replace("line 9", "nine")
    assert (copy.root / "a.py").read_text() == both + "mine\n"
    assert (copy.root / "c.py").exists() and not (copy.root / "b.py").exists()
    assert {n: i.state for n, i in by_name(copy).items()} == {"a.py": READY}
    assert copy.update().names == []


def test_the_same_change_on_both_sides_is_none(repo, copy):
    for root in (repo, copy.root):
        write(root / "b.py", "the same\n")
    assert copy.changed() == [] and copy.review() == []
    news = copy.update()
    assert news.names == [] and news.clashes == []
    write(repo / "b.py", "newer\n")
    assert copy.update().names == ["b.py"]


def test_a_clash_waits_for_the_user(repo, copy):
    write(copy.root / "b.py", "theirs\n")
    write(repo / "b.py", "ours\n")
    news = copy.update()
    assert news.names == [] and news.clashes == ["b.py"]
    assert (copy.root / "b.py").read_text() == "theirs\n"
    item = by_name(copy)["b.py"]
    assert item.state == CLASH and not item.can_go
    assert b"<<<<<<< In the project\nours\n" in item.versions["working"]
    with pytest.raises(ToolError, match="Decide first"):
        copy.bring([item], {})
    assert (repo / "b.py").read_text() == "ours\n"


def test_only_what_is_chosen_comes_in(repo, copy):
    write(copy.root / "a.py", LINES)
    write(copy.root / "deep/er/z.py", "z\n")
    (copy.root / "new/n.py").unlink()
    found = by_name(copy)
    assert {n: i.what for n, i in found.items()} == {
        "a.py": "changed",
        "deep/er/z.py": "new",
        "new/n.py": "deleted",
    }
    changes = copy.bring([found["deep/er/z.py"], found["new/n.py"]], {})
    assert [c.name for c in changes] == ["new/n.py", "deep/er/z.py"]
    assert (repo / "deep/er/z.py").read_text() == "z\n"
    assert not (repo / "new").exists()
    assert (repo / "a.py").read_text() == LINES + "mine\n"
    assert list(by_name(copy)) == ["a.py"]


def test_both_changes_go_together(repo, copy):
    write(copy.root / "a.py", LINES.replace("line 9", "nine") + "mine\n")
    write(repo / "a.py", LINES.replace("line 1", "one") + "mine\n")
    item = by_name(copy)["a.py"]
    assert item.state == MERGED and item.can_go
    copy.bring([item], {})
    both = LINES.replace("line 1", "one").replace("line 9", "nine") + "mine\n"
    assert (repo / "a.py").read_text() == both
    assert (copy.root / "a.py").read_text() == both
    assert copy.changed() == []


@pytest.mark.parametrize(
    "answer, text",
    [
        (Answer("ours"), "ours\n"),
        (Answer("theirs"), "theirs\n"),
        (Answer("text", b"both\n"), "both\n"),
    ],
)
def test_the_user_settles_a_clash(repo, copy, answer, text):
    write(copy.root / "b.py", "theirs\n")
    write(repo / "b.py", "ours\n")
    copy.bring(copy.review(), {"b.py": answer})
    assert (repo / "b.py").read_text() == text
    assert (copy.root / "b.py").read_text() == text
    assert copy.review() == [] and copy.update().names == []


def test_deleted_here_and_changed_there(repo, copy):
    (repo / "b.py").unlink()
    write(copy.root / "b.py", "still of use\n")
    item = by_name(copy)["b.py"]
    assert item.state == CLASH and item.versions["ours"] is None
    copy.bring([item], {"b.py": Answer("delete")})
    assert not (repo / "b.py").exists() and not (copy.root / "b.py").exists()


def test_what_was_shown_is_what_comes_in(repo, copy):
    write(copy.root / "b.py", "one\n")
    item = by_name(copy)["b.py"]
    write(copy.root / "b.py", "two\n")
    with pytest.raises(ToolError, match="b.py changed in the meantime"):
        copy.bring([item], {})
    item = by_name(copy)["b.py"]
    write(repo / "b.py", "the user is faster\n")
    with pytest.raises(ToolError, match="b.py changed in the meantime"):
        copy.bring([item], {})
    assert (repo / "b.py").read_text() == "the user is faster\n"


def test_all_files_or_none(repo, copy, monkeypatch):
    write(copy.root / "a.py", "a\n")
    write(copy.root / "b.py", "changed\n")
    write(copy.root / "c.py", "c\n")
    before = state_of(repo)

    def full(path, data):
        if path.name == "c.py":
            raise OSError("No space left on device")
        path.write_bytes(data)

    monkeypatch.setattr(tools, "write_bytes", full)
    with pytest.raises(OSError, match="No space"):
        copy.bring(copy.review(), {})
    assert state_of(repo) == before
    assert len(copy.review()) == 3


def test_the_last_step_can_be_undone(repo, copy):
    write(copy.root / "b.py", "theirs\n")
    write(repo / "b.py", "ours\n")
    write(copy.root / "z.py", "z\n")
    before = state_of(repo)
    copy.bring(copy.review(), {"b.py": Answer("text", b"both\n")})
    copy.undo()
    assert state_of(repo) == before
    assert (copy.root / "b.py").read_text() == "theirs\n"
    assert {n: i.state for n, i in by_name(copy).items()} == {
        "b.py": CLASH,
        "z.py": READY,
    }
    with pytest.raises(ToolError, match="nothing to undo"):
        copy.undo()


def test_undo_loses_nothing_newer(repo, copy):
    write(copy.root / "b.py", "theirs\n")
    copy.bring(copy.review(), {})
    write(repo / "b.py", "newer\n")
    with pytest.raises(ToolError, match="changed again after this"):
        copy.undo()
    assert (repo / "b.py").read_text() == "newer\n"


@pytest.mark.skipif(os.name == "nt", reason="needs links")
def test_links_are_left_to_the_user(repo, copy, tmp_path):
    (copy.root / "way.out").symlink_to(tmp_path)
    (repo / "new" / "n.py").unlink()
    (repo / "new").rmdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (repo / "new").symlink_to(elsewhere)
    write(copy.root / "new/z.py", "z\n")
    found = by_name(copy)
    assert found["way.out"].state == ODD
    with pytest.raises(ToolError, match="behind a link"):
        copy.bring([found["new/z.py"]], {})
    assert list(elsewhere.iterdir()) == []


def test_a_file_in_the_place_of_a_folder(repo, copy):
    (copy.root / "new/n.py").unlink()
    (copy.root / "new").rmdir()
    write(copy.root / "new", "a file now\n")
    copy.bring(copy.review(), {})
    assert (repo / "new").read_text() == "a file now\n"
    copy.undo()
    assert (repo / "new/n.py").read_text() == "n\n"


@pytest.mark.skipif(os.name == "nt", reason="has no such mark")
def test_a_program_stays_one(repo, copy):
    (copy.root / "b.py").chmod(0o755)
    write(copy.root / "tool.sh", "#!/bin/sh\n")
    (copy.root / "tool.sh").chmod(0o755)
    copy.bring(copy.review(), {})
    assert os.access(repo / "b.py", os.X_OK)
    assert os.access(repo / "tool.sh", os.X_OK)
    assert copy.review() == []


def test_ignored_files_that_the_copies_need(repo, shelf, copy):
    write(repo / ".env", "TOKEN=abc\n")
    assert copy.ignored() == [".env", "build/"]
    shelf.choose(["build/", ".env"])
    assert (copy.root / "build/out.o").read_text() == "result"
    write(copy.root / "build/out.o", "of the copy")
    shelf.choose(["build/"])
    assert (copy.root / "build/out.o").read_text() == "of the copy"
    other = shelf.get("other-1", "other")
    assert (other.root / "build/out.o").exists()
    assert not (other.root / ".env").exists()
    assert copy.review() == [] and other.review() == []


def test_a_damaged_choice_of_ignored_files_is_told(shelf):
    shelf.choose([".env"])
    write(shelf.folder / CHOSEN, '[".env"')
    with pytest.raises(ToolError, match="Choose them again"):
        shelf.get("coder-1", "coder")
    aside = shelf.folder / "ignored-files-unreadable.json"
    assert aside.read_text() == '[".env"'
    assert shelf.get("coder-1", "coder").root.is_dir()


def test_excluded_files_stay_out_whatever_the_encoding(repo, shelf):
    """Older tools write this file in the encoding of the computer."""
    write(repo / ".git/info/exclude", b"# gepr\xfcft\nsecret.txt\n")
    write(repo / "secret.txt", "mine alone\n")
    copy = shelf.get("coder-1", "coder")
    assert not (copy.root / "secret.txt").exists()
    exclude = copy.files / ".git/info/exclude"
    assert exclude.read_bytes().splitlines()[1] == b"secret.txt"
    assert copy.review() == []


def test_a_copy_is_thrown_away(shelf, copy):
    write(copy.root / "b.py", "lost\n")
    shelf.throw_away("coder-1")
    assert not copy.folder.exists() and shelf.copies == {}
    again = shelf.get("coder-1", "coder")
    assert (again.root / "b.py").read_text() == "b\n"
    assert "threw your earlier copy away" in again.news[0]


def test_a_copy_whose_files_are_gone(shelf, copy):
    copy.files.rename(copy.folder / "moved")
    with pytest.raises(ToolError, match="not there any more"):
        copy.update()
    assert "not there any more" in shelf.info(copy).problem


def test_what_git_says_is_passed_on(copy, monkeypatch):
    def broken(*_args, **_options):
        raise GitError("the disk is broken")

    monkeypatch.setattr(copy.shots, "take", broken)
    with pytest.raises(ToolError, match="the disk is broken"):
        copy.review()
