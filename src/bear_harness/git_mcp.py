"""Project-scoped MCP server for named Git operations."""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import threading
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from .git_api import GitError, Repository, redact

_CONFIRM = "Confirm this operation with the user, then pass confirm=true."


def _remote_url(url: str) -> None:
    """MCP must not turn a remote into a second local filesystem endpoint."""
    try:
        parsed = urlsplit(url)
        if (
            "[redacted]" in url
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or (parsed.scheme == "https" and parsed.username is not None)
        ):
            raise ToolError(
                "Remove credentials and URL parameters. "
                "Use Git's credential helper."
            )
        if (
            parsed.scheme in ("https", "ssh")
            and parsed.hostname
            and parsed.path
        ):
            return
        if re.fullmatch(r"[\w.-]+@[\w.-]+:[^\s?#]+", url):
            return
    except ValueError:
        pass
    raise ToolError("Use a credential-free HTTPS or SSH remote URL.")


class _Session:
    def __init__(self, project: Path):
        self.project = project.resolve(strict=True)
        if not self.project.is_dir():
            raise NotADirectoryError(self.project)
        self._identity = self.project.stat()
        self._lock = threading.Lock()

    async def run(self, action: str, **args) -> dict:
        if args.pop("confirm", True) is not True:
            raise ToolError(_CONFIRM)
        # Each request has a cancellation target. Hold the lock until Git
        # stops and releases the index, even if the client cancels.
        repo = Repository(self.project, root_only=True)
        cancelled = threading.Event()
        try:
            return await asyncio.to_thread(
                self._execute, repo, cancelled, action, args
            )
        except asyncio.CancelledError:
            cancelled.set()
            repo.cancel()
            raise
        except GitError as error:
            raise ToolError(redact(str(error))) from None
        except OSError:
            raise ToolError(
                "Cannot access the selected project. Check the folder and Git."
            ) from None

    def _execute(
        self,
        repo: Repository,
        cancelled: threading.Event,
        action: str,
        args: dict,
    ):
        def call(name, /, **options):
            if cancelled.is_set():
                raise GitError("Cancelled.")
            return repo.run(name, **options)

        with self._lock:
            if not os.path.samestat(self._identity, self.project.stat()):
                raise ToolError(
                    "The selected folder has changed. Restart the server."
                )
            if "url" in args:
                _remote_url(args["url"])
            if action in ("fetch", "pull", "push"):
                destination = args.pop("destination")
                _remote_url(destination)
                remotes = call("remotes")["remotes"]
                remote = next(
                    (r for r in remotes if r["name"] == args["remote"]), None
                )
                key = "push_url" if action == "push" else "url"
                if not remote or remote[key + "s"] != [destination]:
                    raise ToolError(
                        f"Specify one configured remote and its exact "
                        f"{key} from git_remotes."
                    )
            return call(action, **args)


def create_server(project: Path, *, allow_write: bool = False) -> MCPServer:
    """Build a fresh server for one project with a fixed set of tools."""
    run = _Session(project).run
    server = MCPServer(
        "bear-harness",
        title="Bear Harness Git",
        instructions=(
            "Use git_status first. File paths are literal and "
            "relative to the repository root. "
            "After any change or conflict, check git_status again. "
            + (
                "Ask the user before sending confirm=true. "
                "Check destinations with git_remotes."
                if allow_write
                else (
                    "Read-only. Writes require starting the server "
                    "with --allow-write."
                )
            )
        ),
        log_level="WARNING",
    )

    def tools(*, read=False, destructive=False, network=False):
        return server.tool(
            structured_output=True,
            annotations=ToolAnnotations(
                readOnlyHint=read,
                destructiveHint=destructive,
                openWorldHint=network,
            ),
        )

    _register_reads(run, tools(read=True))
    if allow_write:
        write = tools()
        risky = tools(destructive=True)
        network = tools(destructive=True, network=True)
        _register_changes(run, write, risky)
        _register_refs(run, write, risky)
        _register_stashes(run, write, risky)
        _register_operations(run, risky)
        _register_remotes(run, risky, network)
    return server


def _register_reads(run, read):
    @read
    async def git_status() -> dict:
        """Show the branch, upstream, changed files, conflicts and operation
        in progress."""
        return await run("status")

    @read
    async def git_diff(
        mode: Literal[
            "worktree", "staged", "untracked", "commit", "stash"
        ] = "worktree",
        path: str = "",
        ref: str = "HEAD",
    ) -> dict:
        """Untracked diffs need a path. Commit and stash diffs use ref, e.g.
        stash@{0}."""
        return await run("diff", mode=mode, path=path, ref=ref)

    @read
    async def git_log(
        limit: int = 100,
        skip: int = 0,
        ref: str = "HEAD",
        path: str = "",
        all_branches: bool = False,
    ) -> dict:
        """Page through commit history, optionally for one file or across all
        branches."""
        return await run(
            "log",
            limit=limit,
            skip=skip,
            ref=ref,
            path=path,
            all_branches=all_branches,
        )

    @read
    async def git_show(ref: str = "HEAD") -> dict:
        """Show a commit's message, author, parents and changed files."""
        return await run("show", ref=ref)

    @read
    async def git_conflict(path: str) -> dict:
        """Read the base, ours, theirs, working file and version for
        git_resolve."""
        return await run("conflict", path=path)

    @read
    async def git_branches() -> dict:
        """List local and remote-tracking branches and their upstreams."""
        return await run("branches")

    @read
    async def git_tags() -> dict:
        """List tags and the commits they name."""
        return await run("tags")

    @read
    async def git_remotes() -> dict:
        """List configured remotes and their fetch and push URLs with
        credentials redacted."""
        return await run("remotes")

    @read
    async def git_stashes() -> dict:
        """List saved stashes with their names and summaries."""
        return await run("stashes")


def _register_changes(run, write, risky):
    @write
    async def git_init(branch: str = "main") -> dict:
        """Initialize a repository in this project."""
        return await run("init", branch=branch)

    @write
    async def git_stage(
        paths: list[str] | None = None, all: bool = False
    ) -> dict:
        """Stage literal paths, or use all=true for the entire project."""
        return await run("stage", paths=paths or [], all=all)

    @write
    async def git_unstage(
        paths: list[str] | None = None, all: bool = False
    ) -> dict:
        """Unstage paths or all changes, keeping working files."""
        return await run("unstage", paths=paths or [], all=all)

    @risky
    async def git_discard(paths: list[str], confirm: bool = False) -> dict:
        """Discard unstaged edits to tracked files. Confirm before restoring
        from the index."""
        return await run("discard", paths=paths, confirm=confirm)

    @risky
    async def git_commit(
        message: str, amend: bool = False, confirm: bool = False
    ) -> dict:
        """Commit staged changes. Replacing the latest commit with amend=true
        needs confirmation."""
        return await run(
            "commit", message=message, amend=amend, confirm=not amend or confirm
        )

    @risky
    async def git_resolve(
        path: str,
        choice: Literal["ours", "theirs", "manual", "mark", "delete"],
        version: str,
        text: str | None = None,
        confirm: bool = False,
    ) -> dict:
        """Confirm and stage a resolution using git_conflict's version.
        Manual needs full text."""
        return await run(
            "resolve",
            path=path,
            choice=choice,
            version=version,
            text=text,
            confirm=confirm,
        )


def _register_refs(run, write, risky):
    @write
    async def git_branch_create(
        name: str, start: str = "", switch: bool = False
    ) -> dict:
        """Create a branch, optionally from a starting ref and switch to it."""
        return await run("branch_create", name=name, start=start, switch=switch)

    @write
    async def git_branch_switch(name: str) -> dict:
        """Switch to a local branch or start tracking a remote branch."""
        return await run("branch_switch", name=name)

    @write
    async def git_branch_rename(name: str, new_name: str) -> dict:
        """Rename a local branch."""
        return await run("branch_rename", name=name, new_name=new_name)

    @risky
    async def git_branch_delete(name: str, confirm: bool = False) -> dict:
        """Confirm and delete a merged local branch."""
        return await run("branch_delete", name=name, confirm=confirm)

    @write
    async def git_tag_create(
        name: str, ref: str = "HEAD", message: str = ""
    ) -> dict:
        """Create a tag. A message makes it an annotated tag."""
        return await run("tag_create", name=name, ref=ref, message=message)

    @risky
    async def git_tag_delete(name: str, confirm: bool = False) -> dict:
        """Confirm and delete a local tag."""
        return await run("tag_delete", name=name, confirm=confirm)


def _register_stashes(run, write, risky):
    @write
    async def git_stash_save(
        message: str = "", include_untracked: bool = False
    ) -> dict:
        """Save local changes to a stash, optionally including untracked
        files."""
        return await run(
            "stash_save", message=message, include_untracked=include_untracked
        )

    @write
    async def git_stash_apply(name: str = "stash@{0}") -> dict:
        """Apply changes while keeping the stash."""
        return await run("stash_apply", name=name)

    @risky
    async def git_stash_pop(
        name: str = "stash@{0}", confirm: bool = False
    ) -> dict:
        """Confirm before applying and removing a stash."""
        return await run("stash_pop", name=name, confirm=confirm)

    @risky
    async def git_stash_drop(
        name: str = "stash@{0}", confirm: bool = False
    ) -> dict:
        """Confirm and permanently drop a stash."""
        return await run("stash_drop", name=name, confirm=confirm)


def _register_operations(run, risky):
    @risky
    async def git_merge(ref: str, confirm: bool = False) -> dict:
        """Confirm and merge a ref into the current branch."""
        return await run("merge", ref=ref, confirm=confirm)

    @risky
    async def git_rebase(ref: str, confirm: bool = False) -> dict:
        """Confirm and replay this branch on a new base."""
        return await run("rebase", ref=ref, confirm=confirm)

    @risky
    async def git_cherry_pick(ref: str, confirm: bool = False) -> dict:
        """Confirm and apply a commit to this branch."""
        return await run("cherry_pick", ref=ref, confirm=confirm)

    @risky
    async def git_revert(ref: str, confirm: bool = False) -> dict:
        """Confirm and create a commit reversing an earlier commit."""
        return await run("revert", ref=ref, confirm=confirm)

    @risky
    async def git_continue(confirm: bool = False) -> dict:
        """Confirm and continue the current operation after resolving
        conflicts."""
        return await run("continue", confirm=confirm)

    @risky
    async def git_abort(confirm: bool = False) -> dict:
        """Confirm and abort the current operation, losing in-progress
        resolutions."""
        return await run("abort", confirm=confirm)

    @risky
    async def git_skip(confirm: bool = False) -> dict:
        """Confirm and skip the current commit when the operation allows it."""
        return await run("skip", confirm=confirm)


def _register_remotes(run, risky, network):
    @risky
    async def git_remote_add(
        name: str, url: str, confirm: bool = False
    ) -> dict:
        """Confirm and add an HTTPS or SSH remote without embedded
        credentials."""
        return await run("remote_add", name=name, url=url, confirm=confirm)

    @risky
    async def git_remote_set_url(
        name: str, url: str, confirm: bool = False
    ) -> dict:
        """Confirm changing a remote's URL. Use credential-free HTTPS or SSH."""
        return await run("remote_set_url", name=name, url=url, confirm=confirm)

    @risky
    async def git_remote_remove(name: str, confirm: bool = False) -> dict:
        """Confirm and remove a remote and its tracking references."""
        return await run("remote_remove", name=name, confirm=confirm)

    @network
    async def git_clone(url: str, confirm: bool = False) -> dict:
        """Confirm cloning an HTTPS or SSH repository into the empty selected
        project."""
        return await run("clone", url=url, confirm=confirm)

    @network
    async def git_fetch(
        remote: str,
        destination: str,
        prune: bool = False,
        confirm: bool = False,
    ) -> dict:
        """Confirm fetching one remote. Set destination to its exact url from
        git_remotes."""
        return await run(
            "fetch",
            remote=remote,
            destination=destination,
            prune=prune,
            confirm=confirm,
        )

    @network
    async def git_pull(
        remote: str,
        destination: str,
        branch: str = "",
        rebase: bool = False,
        confirm: bool = False,
    ) -> dict:
        """Confirm pulling one remote. Set destination to its exact url from
        git_remotes."""
        return await run(
            "pull",
            remote=remote,
            branch=branch,
            rebase=rebase,
            destination=destination,
            confirm=confirm,
        )

    @network
    async def git_push(
        remote: str,
        destination: str,
        branch: str = "",
        set_upstream: bool = False,
        tags: bool = False,
        confirm: bool = False,
    ) -> dict:
        """Confirm publishing commits or tags to the exact push_url from
        git_remotes."""
        return await run(
            "push",
            remote=remote,
            branch=branch,
            destination=destination,
            set_upstream=set_upstream,
            tags=tags,
            confirm=confirm,
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Serve Bear Harness Git tools over local MCP stdio."
    )
    parser.add_argument(
        "project",
        type=Path,
        nargs="?",
        default=Path.cwd(),
        help="Repository root",
    )
    parser.add_argument(
        "--allow-write",
        action="store_true",
        help="Also expose tools that change Git or files",
    )
    options = parser.parse_args()
    try:
        server = create_server(options.project, allow_write=options.allow_write)
    except OSError:
        parser.error("Select an existing project directory.")
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
