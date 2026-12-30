"""Integration tests against temporary offline Git repositories."""

import shutil
import subprocess

import pytest

from bear_harness import git_process
from bear_harness.git_api import GitError, Repository, redact

pytestmark = pytest.mark.skipif(
    not shutil.which("git"), reason="Git is not installed"
)


@pytest.fixture(autouse=True)
def identity(monkeypatch, tmp_path):
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    for key in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{key}_NAME", "Bear Test")
        monkeypatch.setenv(f"GIT_{key}_EMAIL", "test@example.org")


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "work"
    path.mkdir()
    repo = Repository(path)
    assert not repo.run("status")["is_repo"]
    repo.run("init")
    assert (
        repo.run("status")["branch"] == "main"
        and not repo.run("log")["commits"]
    )
    return repo


def save(repo, content, subject="Change source", filename="source.txt"):
    (repo.project / filename).write_bytes(content)
    repo.run("stage", paths=[filename])
    repo.run("commit", message=subject)
    return repo.run("status")["head"]


def _commit_literal_path(repo, name):
    path = repo.project / name
    path.write_bytes(b"abc\n")
    other = repo.project / "-file a.txt"
    other.write_bytes(b"other")
    assert "+abc" in repo.run("diff", mode="untracked", path=name)["text"]
    repo.run("stage", paths=[name])
    assert "+abc" in repo.run("diff", mode="staged")["text"]
    repo.run("unstage", paths=[name])
    assert path.exists() and not repo.run("diff", mode="staged")["text"]
    repo.run("stage", paths=[name])
    repo.run("commit", message="First")
    first = repo.run("status")["head"]
    assert repo.run("show")["files"] == [name]
    assert "+abc" in repo.run("diff", mode="commit")["text"]
    path.write_bytes(b"new\n")
    assert "+new" in repo.run("diff", path=name)["text"]
    repo.run("discard", paths=[name])
    assert path.read_bytes() == b"abc\n"
    other.unlink()
    return path, first


def test_stage_amend_history_rename_and_discard(repo):
    name = "-file [ab].txt"
    path, first = _commit_literal_path(repo, name)
    path.rename(repo.project / "new file.txt")
    repo.run("stage", all=True)
    (entry,) = repo.run("status")["entries"]
    assert entry["original"] == name and entry["index"] == "R"
    repo.run("unstage", paths=[entry["path"]])
    assert not repo.run("diff", mode="staged")["text"]
    repo.run("stage", all=True)
    repo.run("commit", message="Rename")
    repo.run("commit", message="Amended\n\nBody", amend=True)
    history = repo.run("log")["commits"]
    assert [item["subject"] for item in history] == ["Amended", "First"]
    assert history[0]["parents"] == [first] and history[1]["hash"] == first
    assert repo.run("log", skip=1, limit=1)["commits"] == history[1:]
    assert repo.run("show")["commit"]["message"].endswith("Body")


def test_branch_tag_and_sequences(repo):
    base = save(repo, b"base")
    repo.run("tag_create", name="v1", message="Release")
    assert repo.run("tags")["tags"][0]["name"] == "v1"
    repo.run("branch_create", name="topic", switch=True)
    change = save(repo, b"next")
    repo.run("branch_rename", name="topic", new_name="feature")
    repo.run("branch_switch", name="main")
    repo.run("cherry_pick", ref=change)
    repo.run("revert", ref="HEAD")
    assert (repo.project / "source.txt").read_bytes() == b"base"
    repo.run("branch_create", name="unused", start=base)
    repo.run("branch_delete", name="unused")
    repo.run("tag_delete", name="v1")
    repo.run("rebase", ref="HEAD")


def test_stash_round_trip_with_untracked_file(repo):
    save(repo, b"base")
    path = repo.project / "source.txt"
    path.write_bytes(b"stash this")
    untracked = repo.project / "other"
    untracked.write_bytes(b"also")
    repo.run("stash_save", message="work", include_untracked=True)
    assert not untracked.exists()
    (stash,) = repo.run("stashes")["stashes"]
    assert "work" in stash["subject"]
    assert (
        "stash this"
        in repo.run("diff", mode="stash", ref=stash["name"])["text"]
    )
    repo.run("stash_apply", name=stash["name"])
    repo.run("stash_drop")
    repo.run("stash_save", include_untracked=True)
    repo.run("stash_pop")
    assert path.read_bytes() == b"stash this" and untracked.exists()
    assert not repo.run("stashes")["stashes"]


def conflict(repo, binary=False, delete=False):
    prefix = b"\0" if binary else b""
    save(repo, prefix + b"base\n")
    repo.run("branch_create", name="side", switch=True)
    if delete:
        (repo.project / "source.txt").unlink()
        repo.run("stage", all=True)
        repo.run("commit", message="Delete")
    else:
        save(repo, prefix + b"side\n")
    repo.run("branch_switch", name="main")
    save(repo, prefix + b"main\n")
    with pytest.raises(GitError):
        repo.run("merge", ref="side")
    state = repo.run("status")
    assert state["operation"] == "merge" and state["entries"][0]["conflict"]
    return repo.run("conflict", path="source.txt")


def _check_stale_resolution(repo, choice, details, path):
    path.write_bytes(b"editor\n")
    with pytest.raises(GitError, match="changed"):
        repo.run(
            "resolve",
            path=path.name,
            version=details["version"],
            choice=choice,
            text="joined\n",
        )
    assert path.read_bytes() == b"editor\n"


@pytest.mark.parametrize(
    "choice", ["ours", "theirs", "manual", "mark", "delete"]
)
def test_conflict_resolution_and_stale_edits(repo, choice):
    details = conflict(repo)
    assert (
        details["base"] == "base\n"
        and details["ours"] == "main\n"
        and details["theirs"] == "side\n"
    )
    assert "<<<<<<<" in details["working"] and not details["binary"]
    path = repo.project / "source.txt"
    _check_stale_resolution(repo, choice, details, path)
    new = repo.run("conflict", path=path.name)
    repo.run(
        "resolve",
        path=path.name,
        version=new["version"],
        choice=choice,
        text="joined\n",
    )
    assert not any(item["conflict"] for item in repo.run("status")["entries"])
    repo.run("continue")
    expected = {
        "ours": b"main\n",
        "theirs": b"side\n",
        "manual": b"joined\n",
        "mark": b"editor\n",
        "delete": None,
    }
    assert (path.read_bytes() if path.exists() else None) == expected[choice]
    assert not repo.run("status")["operation"]


def test_binary_missing_side_and_abort(repo):
    details = conflict(repo, binary=True)
    assert details["binary"] and details["theirs"] is not None
    path = repo.project / "source.txt"
    with pytest.raises(GitError):
        repo.run(
            "resolve",
            path=path.name,
            choice="manual",
            version=details["version"],
            text="x",
        )
    repo.run(
        "resolve", path=path.name, choice="theirs", version=details["version"]
    )
    assert path.read_bytes() == b"\0side\n"
    repo.run("abort")
    assert path.read_bytes() == b"\0main\n"


def test_resolve_missing_side(repo):
    details = conflict(repo, delete=True)
    assert details["theirs"] is None
    repo.run(
        "resolve",
        path="source.txt",
        choice="theirs",
        version=details["version"],
    )
    assert not (repo.project / "source.txt").exists()


def _publish_local_remote(repo, tmp_path):
    save(repo, b"base")
    bare = tmp_path / "origin.git"
    subprocess.run(
        ["git", "init", "--bare", "--initial-branch=main", str(bare)],
        check=True,
    )
    repo.run("remote_add", name="origin", url=str(bare))
    (remote,) = repo.run("remotes")["remotes"]
    assert remote["urls"] == remote["push_urls"] == [str(bare)]
    repo.run("push", remote="origin", set_upstream=True)
    assert repo.run("status")["upstream"] == "origin/main"
    return bare


def test_local_remote_round_trip(repo, tmp_path):
    bare = _publish_local_remote(repo, tmp_path)
    destination = tmp_path / "second"
    destination.mkdir()
    clone = Repository(destination)
    clone.run("clone", url=str(bare))
    save(clone, b"remote")
    assert clone.run("status")["ahead"] == 1
    clone.run("push")
    repo.run("fetch", remote="origin")
    assert repo.run("status")["behind"] == 1
    repo.run("pull", remote="origin")
    assert (repo.project / "source.txt").read_bytes() == b"remote"
    repo.run("tag_create", name="published")
    repo.run("push", remote="origin", tags=True, branch="", set_upstream=False)
    repo.run("branch_create", name="new-topic")
    repo.run("push", branch="new-topic")
    clone.run("fetch", prune=True)
    assert clone.run("tags")["tags"][0]["name"] == "published"
    clone.run("branch_switch", name="origin/new-topic")
    assert clone.run("status")["branch"] == "new-topic"
    clone.run("remote_set_url", name="origin", url=bare.as_uri())
    assert clone.run("remotes")["remotes"][0]["url"] == bare.as_uri()
    clone.run("remote_remove", name="origin")
    assert not clone.run("remotes")["remotes"]


def test_repository_scope(repo):
    save(repo, b"base")
    child = repo.project / "folder"
    child.mkdir()
    assert Repository(child).run("status")["root"] == str(repo.project)
    with pytest.raises(GitError, match="repository root"):
        Repository(child, root_only=True).run("status")


def test_invalid_options_are_rejected(repo):
    for action, options in [
        ("stage", {}),
        ("stage", {"paths": ["../elsewhere"]}),
        ("discard", {"paths": ["."]}),
        ("branch_create", {"name": "--force"}),
        ("stage", {"all": True, "paths": ["source.txt"]}),
        ("unstage", {"paths": "file"}),
        ("remove", {}),
        ("log", {"limit": -1}),
        ("log", {"unexpected": 1}),
        ("log", {"skip": True}),
        ("log", {"all_branches": 1}),
        ("log", {"path": None}),
        (
            "remote_add",
            {"name": "origin", "url": "https://me:pass@example.org/test"},
        ),
        ("commit", {"message": "hello", "extra": True}),
        ("push", {"remote": "--force"}),
    ]:
        with pytest.raises(GitError):
            repo.run(action, **options)
    assert "pass" not in redact("https://me:pass@example.org")


def test_output_and_time_limits(repo, monkeypatch):
    save(repo, b"base")
    monkeypatch.setattr(git_process, "DIFF_LIMIT", 10)
    assert repo.run("diff", mode="commit")["truncated"]
    monkeypatch.setattr(git_process, "TIMEOUT", 0)
    with pytest.raises(GitError, match="timed out"):
        repo.run("status")


def test_rebase_skip_and_safe_branch_deletion(repo):
    save(repo, b"base\n")
    repo.run("branch_create", name="other", switch=True)
    target = save(repo, b"other\n")
    repo.run("branch_switch", name="main")
    save(repo, b"main\n")
    with pytest.raises(GitError):
        repo.run("branch_delete", name="other")
    with pytest.raises(GitError):
        repo.run("rebase", ref="other")
    assert repo.run("status")["operation"] == "rebase"
    repo.run("skip")
    state = repo.run("status")
    assert (
        state["head"] == target
        and state["branch"] == "main"
        and not state["operation"]
    )


def test_discard_preserves_untracked_staged_and_directory_contents(repo):
    path = repo.project / "source.txt"
    save(repo, b"original")
    path.write_bytes(b"indexed")
    repo.run("stage", paths=[path.name])
    path.write_bytes(b"working")
    repo.run("discard", paths=[path.name])
    assert path.read_bytes() == b"indexed"
    path.unlink()
    path.mkdir()
    other = path / "notes.txt"
    other.write_bytes(b"keep")
    for name in [path.name, "source.txt/notes.txt"]:
        with pytest.raises(GitError):
            repo.run("discard", paths=[name])
    assert other.read_bytes() == b"keep"


def test_cancel_before_next_command_and_reuse(repo, monkeypatch):
    command = git_process.command

    def cancel_after_discovery(*args, **kwargs):
        result = command(*args, **kwargs)
        repo.cancel()
        return result

    with monkeypatch.context() as patch:
        patch.setattr(git_process, "command", cancel_after_discovery)
        with pytest.raises(GitError, match="cancelled"):
            repo.run("status")
    assert repo.run("status")["is_repo"]


def test_selection_is_independent_of_inherited_git_repository(
    repo, tmp_path, monkeypatch
):
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.setenv("GIT_DIR", str(repo.project / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(repo.project))
    monkeypatch.setenv("GIT_INDEX_FILE", str(repo.project / ".git" / "index"))
    nested = Repository(other)
    assert not nested.run("status")["is_repo"]
    nested.run("init", branch="second")
    save(nested, b"second")
    assert (
        nested.run("status")["branch"] == "second"
        and not repo.run("status")["head"]
    )


def test_more_than_one_push_destination_is_not_accepted(repo, tmp_path):
    save(repo, b"base")
    repo.run("remote_add", name="origin", url=str(tmp_path / "first"))
    for folder in ("first", "second"):
        subprocess.run(
            [
                "git",
                "remote",
                "set-url",
                "--push",
                "--add",
                "origin",
                str(tmp_path / folder),
            ],
            cwd=repo.project,
            check=True,
        )
    (remote,) = repo.run("remotes")["remotes"]
    assert len(remote["push_urls"]) == 2
    with pytest.raises(GitError, match="single push address"):
        repo.run("push", remote="origin")


def test_history_preserves_options_and_literal_path_filter(repo):
    path = "chip[1].vhd"
    first = save(repo, b"a", "initial", path)
    save(repo, b"b", "other", "chip1.vhd")
    repo.run("branch_create", name="work", switch=True)
    last = save(repo, b"c", "update", path)
    repo.run("branch_switch", name="main")
    result = repo.run("log", all_branches=True, path=path, skip=1, limit=1)
    assert [commit["hash"] for commit in result["commits"]] == [first]
    branch = repo.run("log", ref="work", path=path, limit=1)
    assert branch["commits"][0]["hash"] == last
    assert repo.run("log", path=path)["commits"] == result["commits"]
