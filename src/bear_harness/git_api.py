"""Shared, synchronous Git operations for the desktop and local MCP server."""

from __future__ import annotations

import inspect
import os
import re
import time

from . import git_process
from .git_conflict_files import ConflictFiles
from .git_history import History, LogQuery
from .git_process import GitError, redact
from .git_refs import References
from .git_worktree import _records, _url

_NETWORK = {"clone", "fetch", "pull", "push"}
_BOOL = {
    "all",
    "all_branches",
    "amend",
    "switch",
    "prune",
    "rebase",
    "tags",
    "set_upstream",
    "include_untracked",
}


def _valid_paths(value) -> bool:
    return isinstance(value, list) and all(isinstance(p, str) for p in value)


def _check_args(options: dict) -> None:
    for key, value in options.items():
        if key in _BOOL:
            valid = type(value) is bool
        elif key in ("skip", "limit"):
            valid = type(value) is int
        elif key == "paths":
            valid = _valid_paths(value)
        elif key == "text" and value is None:
            continue
        else:
            valid = isinstance(value, str) and "\0" not in value
        if not valid:
            raise GitError(f"Invalid value for {key}.")


class Repository(History, References, ConflictFiles):
    """Find the owning worktree on each call without changing directories."""

    def run(self, action: str, **kwargs) -> dict:
        """Run one action with validated options or raise GitError."""
        if not self._busy.acquire(blocking=False):
            raise GitError("Another Git operation is running.")
        try:
            self._cancelled.clear()
            method = self._bind(action, kwargs)
            timeout = (
                git_process.NETWORK_TIMEOUT
                if action in _NETWORK
                else git_process.TIMEOUT
            )
            self._budget = git_process.Budget(
                self._cancelled, time.monotonic() + timeout
            )
            self._discover(action)
            return method(**kwargs)
        except (OSError, ValueError) as exc:
            raise GitError(redact(str(exc))) from exc
        finally:
            self._busy.release()

    def _bind(self, action, kwargs):
        if not isinstance(action, str) or not re.fullmatch("[a-z_]+", action):
            raise GitError("Unknown Git action.")
        method = getattr(self, "_do_" + action, None)
        if method is None:
            raise GitError("Unknown Git action.")
        try:
            target = LogQuery if action == "log" else method
            inspect.signature(target).bind(**kwargs)
        except TypeError as exc:
            raise GitError(f"Invalid arguments for {action}. {exc}") from exc
        _check_args(kwargs)
        return method

    def _do_init(self, branch: str = "main") -> dict:
        return self._write(
            "init", "--initial-branch", self._validate_ref(branch), "."
        )

    def _do_clone(self, url: str) -> dict:
        if any(self.project.iterdir()):
            raise GitError("Choose an empty folder for the clone.")
        return self._write("clone", "--", _url(url), ".")

    def _selection(self, paths: list[str] | None, every: bool) -> list[str]:
        if every and paths or not every and not paths:
            raise GitError("Select files or explicitly choose all changes.")
        return ["."] if every else [self._path(path) for path in paths]

    def _do_stage(
        self, paths: list[str] | None = None, all: bool = False
    ) -> dict:
        return self._write("add", "--all", "--", *self._selection(paths, all))

    def _do_unstage(
        self, paths: list[str] | None = None, all: bool = False
    ) -> dict:
        files = self._selection(paths, all)
        if not self._has_head():
            return self._write(
                "rm", "--cached", "--ignore-unmatch", "-r", "--", *files
            )
        if not all:
            for entry in self._do_status()["entries"]:
                if entry["index"] == "R" and entry["path"] in files:
                    files.append(entry["original"])
        return self._write("restore", "--staged", "--", *files)

    def _do_discard(self, paths: list[str]) -> dict:
        files = self._selection(paths, False)
        if any(
            (self.root / p).is_dir() and not (self.root / p).is_symlink()
            for p in files
        ):
            raise GitError("Choose individual tracked files to discard.")
        tracked = _records(
            self._git("ls-files", "--stage", "-z", "--", *files).data
        )
        if any(
            not entry.partition(b"\t")[0].endswith(b" 0") for entry in tracked
        ):
            raise GitError(
                "Resolve conflicted files before discarding changes."
            )
        if {os.fsdecode(entry.partition(b"\t")[2]) for entry in tracked} != set(
            files
        ):
            raise GitError(
                "Only explicitly selected tracked files can be discarded."
            )
        return self._write("restore", "--worktree", "--", *files)

    def _do_commit(self, message: str, amend: bool = False) -> dict:
        if not message.strip():
            raise GitError("Enter a commit message.")
        return self._write(
            "commit", *(["--amend"] if amend else []), "-m", message
        )

    def _do_merge(self, ref: str) -> dict:
        return self._write("merge", "--no-edit", self._commit_id(ref))

    def _do_rebase(self, ref: str) -> dict:
        return self._write("rebase", self._commit_id(ref))

    def _do_cherry_pick(self, ref: str) -> dict:
        return self._write("cherry-pick", self._commit_id(ref))

    def _do_revert(self, ref: str) -> dict:
        return self._write("revert", "--no-edit", self._commit_id(ref))

    def _sequence(self, step: str) -> dict:
        operation = self._operation()
        if not operation:
            raise GitError("There is no Git operation in progress.")
        if step == "skip" and operation == "merge":
            raise GitError("A merge cannot be skipped. Continue or abort it.")
        return self._write(operation, "--" + step)

    def _do_continue(self) -> dict:
        return self._sequence("continue")

    def _do_abort(self) -> dict:
        return self._sequence("abort")

    def _do_skip(self) -> dict:
        return self._sequence("skip")
