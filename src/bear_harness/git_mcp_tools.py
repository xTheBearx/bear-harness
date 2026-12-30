"""Declare Git MCP tools and their input schemas for a bound session."""

from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import Literal

from .git_history import LogQuery


@dataclass
class Resolution:
    """Confirm and stage a resolution using git_conflict's version.
    Manual needs full text."""

    path: str
    choice: Literal["ours", "theirs", "manual", "mark", "delete"]
    version: str
    text: str | None = None
    confirm: bool = False


@dataclass
class Pull:
    """Confirm pulling one remote. Set destination to its exact url from
    git_remotes."""

    remote: str
    destination: str
    branch: str = ""
    rebase: bool = False
    confirm: bool = False


@dataclass
class Push:
    """Confirm publishing commits or tags to the exact push_url from
    git_remotes."""

    remote: str
    destination: str
    branch: str = ""
    set_upstream: bool = False
    tags: bool = False
    confirm: bool = False


def _register_request(run, register, action, model):
    """Keep existing flat MCP arguments while sharing typed option records."""

    async def invoke(**values) -> dict:
        return await run(action, **vars(model(**values)))

    invoke.__name__ = "git_" + action
    invoke.__doc__ = model.__doc__
    # MCP infers the JSON schema from the signature. A single model parameter
    # would add a nested object and break existing clients.
    invoke.__signature__ = inspect.signature(model, eval_str=True).replace(
        return_annotation=dict
    )
    register(invoke)


def register_reads(run, read):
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

    _register_request(run, read, "log", LogQuery)
    _register_details(run, read)
    _register_lists(run, read)


def _register_details(run, read):
    @read
    async def git_show(ref: str = "HEAD") -> dict:
        """Show a commit's message, author, parents and changed files."""
        return await run("show", ref=ref)

    @read
    async def git_conflict(path: str) -> dict:
        """Read the base, ours, theirs, working file and version for
        git_resolve."""
        return await run("conflict", path=path)


def _register_lists(run, read):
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


def register_changes(run, write, risky):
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

    _register_index_edits(run, risky)


def _register_index_edits(run, risky):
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

    _register_request(run, risky, "resolve", Resolution)


def register_refs(run, write, risky):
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

    _register_tags(run, write, risky)


def _register_tags(run, write, risky):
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


def register_stashes(run, write, risky):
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


def register_operations(run, risky):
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

    _register_sequences(run, risky)


def _register_sequences(run, risky):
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


def register_remotes(run, risky, network):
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

    _register_network(run, network)


def _register_network(run, network):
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

    _register_request(run, network, "pull", Pull)
    _register_request(run, network, "push", Push)
