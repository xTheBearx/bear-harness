"""Exercise Git tools over stdio and the SDK's in-memory MCP transport."""

import asyncio
import json
import os
import shutil
import subprocess
import sys
import threading

import pytest
from mcp import Client, StdioServerParameters

from bear_harness.git_api import GitError, Repository
from bear_harness.git_mcp import _Session, create_server
from bear_harness.mcp_client import McpTools
from bear_harness.tools import ToolError

pytestmark = pytest.mark.skipif(
    not shutil.which("git"), reason="Git is not installed"
)

READS = {
    "status",
    "diff",
    "log",
    "show",
    "conflict",
    "remotes",
    "branches",
    "tags",
    "stashes",
}
WRITES = {
    "init",
    "clone",
    "stage",
    "unstage",
    "discard",
    "commit",
    "resolve",
    "branch_create",
    "branch_switch",
    "branch_rename",
    "branch_delete",
    "tag_create",
    "tag_delete",
    "remote_add",
    "remote_remove",
    "remote_set_url",
    "fetch",
    "pull",
    "push",
    "stash_save",
    "stash_apply",
    "stash_pop",
    "stash_drop",
    "merge",
    "rebase",
    "cherry_pick",
    "revert",
    "continue",
    "abort",
    "skip",
}


def git(folder, *args):
    return subprocess.run(
        ["git", *args],
        cwd=folder,
        text=True,
        capture_output=True,
        check=True,
        timeout=10,
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    folder = tmp_path / "test project"
    folder.mkdir()
    git(folder, "init", "-b", "main")
    git(folder, "config", "user.name", "Test User")
    git(folder, "config", "user.email", "test@example.invalid")
    git(folder, "config", "core.autocrlf", "false")
    (folder / "test file").write_bytes(b"original\n")
    git(folder, "add", "test file")
    git(folder, "commit", "-m", "Initial")
    return folder


async def ok(client, tool_name, **kwargs):
    result = await client.call_tool(f"git_{tool_name}", kwargs)
    assert not result.is_error, result.content
    assert result.structured_content == json.loads(result.content[0].text)
    return result.structured_content


async def error(client, tool_name, **kwargs):
    result = await client.call_tool(f"git_{tool_name}", kwargs)
    assert result.is_error, result.content
    return result.content[0].text


class _Approvals:
    def __init__(self):
        self.approvals = []

    async def approve(self, ask):
        assert ask.kind == "outside"  # so that no lead decides it
        self.approvals.append(ask.always_key)
        return None if len(self.approvals) == 1 else "Declined"

    def error(self, text):
        pytest.fail(text)


async def test_stdio_read_only_by_default_and_harness_approves_each_call(
    repo, tmp_path
):
    config = tmp_path / "mcp.json"
    command = {
        "command": sys.executable,
        "args": ["-m", "bear_harness.git_mcp"],
    }
    config.write_text(
        json.dumps({"mcpServers": {"git": command}}), encoding="utf-8"
    )
    ui = _Approvals()
    async with McpTools(config, repo, ui) as tools:
        assert set(tools.tools) == {f"mcp:git:git_{name}" for name in READS}
        assert "worktree" in tools.describe("mcp:git:git_diff")
        name = "mcp:git:git_status"
        status = json.loads(await tools.call(name, {}))
        assert status["branch"] == "main"
        with pytest.raises(ToolError, match="Declined"):
            await tools.call(name, {})
        assert ui.approvals == [name, name]
        client, _ = tools.tools[name]
        assert (await client.call_tool("git_stage", {"all": True})).is_error


async def test_harness_git_writes_require_individual_approval(repo, tmp_path):
    class UI:
        approvals = []

        async def approve(self, ask):
            assert ask.kind == "git"
            self.approvals.append((ask.always_key, json.loads(ask.detail)))
            return "Declined" if len(self.approvals) > 1 else None

        def error(self, text):
            pytest.fail(text)

    config = tmp_path / "mcp.json"
    command = {
        "command": sys.executable,
        "args": ["-I", "-m", "bear_harness.git_mcp", "--allow-write"],
    }
    config.write_text(
        json.dumps({"mcpServers": {"custom": command}}), encoding="utf-8"
    )
    ui = UI()
    (repo / "new").write_text("new")
    async with McpTools(config, repo, ui) as tools:
        assert len(tools.tools) == 39
        args = {"paths": ["new"]}
        await tools.call("mcp:custom:git_stage", args)
        with pytest.raises(ToolError, match="Declined"):
            await tools.call("mcp:custom:git_unstage", args)
        assert ui.approvals == [("", args), ("", args)]
        assert git(repo, "diff", "--cached", "--name-only") == "new"


async def test_stdio_write_switch_uses_explicit_project_not_client_directory(
    tmp_path,
):
    folder = tmp_path / "selected project"
    folder.mkdir()
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "bear_harness.git_mcp", "--allow-write", str(folder)],
        cwd=tmp_path,
    )
    async with Client(server) as client:
        assert not (await ok(client, "status"))["is_repo"]
        await ok(client, "init", branch="topic")
        assert (await ok(client, "status"))["branch"] == "topic"
        assert (folder / ".git").is_dir() and not (tmp_path / ".git").exists()


async def test_every_registration_has_the_expected_permissions(repo):
    network = {"clone", "fetch", "pull", "push"}
    ordinary_writes = {
        "init",
        "stage",
        "unstage",
        "branch_create",
        "branch_switch",
        "branch_rename",
        "tag_create",
        "stash_save",
        "stash_apply",
    }
    async with Client(create_server(repo, allow_write=True)) as client:
        tools = (await client.list_tools()).tools
        for tool in tools:
            name = tool.name.removeprefix("git_")
            hints = tool.annotations
            assert hints.read_only_hint == (name in READS), name
            assert hints.open_world_hint == (name in network), name
            destructive = name in WRITES - ordinary_writes
            assert hints.destructive_hint == destructive, name
            if destructive:
                confirm = tool.input_schema["properties"]["confirm"]
                assert confirm["default"] is False, name


async def test_typed_discovery_changes_and_confirmations(repo):
    async with Client(create_server(repo, allow_write=True)) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert set(tools) == {f"git_{name}" for name in READS | WRITES}
        assert tools["git_status"].annotations.read_only_hint
        assert tools["git_push"].annotations.open_world_hint
        assert tools["git_discard"].annotations.destructive_hint
        assert (
            "manual"
            in tools["git_resolve"].input_schema["properties"]["choice"]["enum"]
        )

        path = repo / "test file"
        path.write_bytes(b"edited\n")
        assert "+edited" in (await ok(client, "diff", path=path.name))["text"]
        assert "confirm" in await error(client, "discard", paths=[path.name])
        assert path.read_bytes() == b"edited\n"
        await ok(client, "stage", paths=[path.name])
        assert "+edited" in (await ok(client, "diff", mode="staged"))["text"]
        assert "confirm" in await error(
            client, "commit", message="Replace", amend=True
        )
        await ok(client, "commit", message="Update")
        assert (await ok(client, "log", limit=1))["commits"][0][
            "subject"
        ] == "Update"
        assert (await ok(client, "show"))["files"] == [path.name]
        assert git(repo, "rev-list", "--count", "HEAD") == "2"


async def test_project_scope_is_fixed_and_paths_cannot_escape(repo):
    nested = repo / "sub"
    nested.mkdir()
    async with Client(create_server(nested, allow_write=True)) as client:
        await error(client, "status")
        await error(client, "stage", all=True)
    async with Client(create_server(repo, allow_write=True)) as client:
        await error(client, "diff", path="../outside")
        await error(client, "stage", paths=[".git/config"])
        await error(client, "clone", url=str(repo.parent), confirm=True)
        assert git(repo, "status", "--porcelain") == ""


async def _check_redacted_remote(repo, client):
    git(
        repo,
        "remote",
        "add",
        "bad",
        "https://example:private@host.invalid/repo?key=value",
    )
    remotes = await ok(client, "remotes")
    assert "private" not in str(remotes) and "key=value" not in str(remotes)
    refusal = await error(
        client,
        "remote_add",
        name="origin",
        url="https://private@host.invalid/r",
        confirm=True,
    )
    assert "private" not in refusal and git(repo, "remote") == "bad"


async def _check_changed_destination(client, repo, target, pushes):
    git(
        repo,
        "remote",
        "set-url",
        "--push",
        "origin",
        "https://other.invalid/repo",
    )
    why = await error(
        client, "push", remote="origin", destination=target, confirm=True
    )
    assert "push_url" in why and len(pushes) == 1


async def test_remote_confirmation_pins_destination_and_hides_credentials(
    repo, monkeypatch
):
    pushes = []

    def push(self, **options):
        pushes.append(options)
        return {"message": "sent"}

    monkeypatch.setattr(Repository, "_do_push", push)
    target = "https://example.invalid/project.git"
    async with Client(create_server(repo, allow_write=True)) as client:
        await _check_redacted_remote(repo, client)
        await ok(client, "remote_add", name="origin", url=target, confirm=True)
        assert "confirm" in await error(
            client, "push", remote="origin", destination=target
        )
        assert not pushes
        await ok(
            client, "push", remote="origin", destination=target, confirm=True
        )
        assert len(pushes) == 1 and pushes[0]["remote"] == "origin"
        await _check_changed_destination(client, repo, target, pushes)


def _diverge(repo):
    path = repo / "test file"
    git(repo, "switch", "-c", "other")
    path.write_bytes(b"their change\n")
    git(repo, "commit", "-am", "Their change")
    git(repo, "switch", "main")
    path.write_bytes(b"our change\n")
    git(repo, "commit", "-am", "Our change")
    return path


async def test_resolve_conflict_requires_current_version_and_confirmation(repo):
    path = _diverge(repo)
    async with Client(create_server(repo, allow_write=True)) as client:
        await error(client, "merge", ref="other", confirm=True)
        assert (await ok(client, "status"))["operation"] == "merge"
        current = await ok(client, "conflict", path=path.name)
        assert (
            current["ours"] == "our change\n"
            and current["theirs"] == "their change\n"
        )
        resolution = dict(
            path=path.name,
            choice="manual",
            text="merged\n",
            version=current["version"],
        )
        assert "confirm" in await error(client, "resolve", **resolution)
        path.write_bytes(b"my later edit\n")
        await error(client, "resolve", **resolution, confirm=True)
        assert path.read_bytes() == b"my later edit\n"
        resolution["version"] = (await ok(client, "conflict", path=path.name))[
            "version"
        ]
        await ok(client, "resolve", **resolution, confirm=True)
        assert (
            path.read_bytes() == b"merged\n"
            and git(repo, "ls-files", "-u") == ""
        )
        await ok(client, "continue", confirm=True)
        assert (await ok(client, "status"))["operation"] == ""


async def test_cancellation_stops_the_active_git_operation(repo, monkeypatch):
    started, stopped = threading.Event(), threading.Event()

    def blocking(self, action, **kwargs):
        started.set()
        stopped.wait(4)
        raise GitError("Cancelled.")

    monkeypatch.setattr(Repository, "run", blocking)
    monkeypatch.setattr(Repository, "cancel", lambda self: stopped.set())
    task = asyncio.create_task(_Session(repo).run("status"))
    assert await asyncio.to_thread(started.wait, 3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert stopped.is_set()


@pytest.mark.parametrize(
    ("tool", "required", "defaults"),
    [
        (
            "log",
            set(),
            {
                "limit": 100,
                "skip": 0,
                "ref": "HEAD",
                "path": "",
                "all_branches": False,
            },
        ),
        (
            "pull",
            {"remote", "destination"},
            {"branch": "", "rebase": False, "confirm": False},
        ),
        (
            "push",
            {"remote", "destination"},
            {
                "branch": "",
                "set_upstream": False,
                "tags": False,
                "confirm": False,
            },
        ),
        (
            "resolve",
            {"path", "choice", "version"},
            {"text": None, "confirm": False},
        ),
    ],
)
async def test_flat_tool_arguments_and_safe_defaults(
    repo, tool, required, defaults
):
    async with Client(create_server(repo, allow_write=True)) as client:
        catalog = await client.list_tools()
    record = next(t for t in catalog.tools if t.name == "git_" + tool)
    schema = record.input_schema
    assert set(schema.get("required", [])) == required
    properties = schema["properties"]
    assert set(properties) == required | defaults.keys()
    assert {k: properties[k]["default"] for k in defaults} == defaults
