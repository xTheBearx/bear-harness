"""Manage repository discovery, process budgets and literal Git paths."""

from __future__ import annotations

import os
import re
import threading
from pathlib import Path

from . import git_process
from .git_process import GitError, Result, redact


def _name(value: str) -> str:
    if not value or value.startswith("-") or any(ord(ch) < 32 for ch in value):
        raise GitError("Enter a valid Git name or reference.")
    return value


def _url(url: str) -> str:
    _name(url)
    if url.strip() != url or "::" in url.split("/", 1)[0]:
        raise GitError("Enter a Git address or local folder.")
    if "://" in url and not re.match(r"^(https?|ssh|git|file)://", url, re.I):
        raise GitError("Use an HTTP, HTTPS, SSH, Git or local file address.")
    if redact(url) != url:
        raise GitError(
            "Use a remote address without "
            "embedded credentials or query parameters."
        )
    return url


def _records(data: bytes) -> list[bytes]:
    return data.removesuffix(b"\0").split(b"\0") if data else []


def _illegal_part(part: str) -> bool:
    return part in ("", ".", "..") or part.casefold() == ".git"


class Worktree:
    """Shared context for a single operation, including nested Git calls."""

    def __init__(self, project: Path, *, root_only: bool = False):
        self.root_only = root_only
        self.project = Path(project).resolve()
        self.root = self.project
        self._cancelled = threading.Event()
        self._busy = threading.Lock()

    def cancel(self) -> None:
        self._cancelled.set()

    def _discover(self, action: str) -> None:
        self.root = self.project
        if not self.project.is_dir():
            raise GitError("Choose an existing project folder.")
        found = self._git("rev-parse", "--show-toplevel", accepted=(0, 128))
        self._is_repo = found.code == 0
        if self._is_repo:
            self.root = Path(
                os.fsdecode(found.data.removesuffix(b"\n"))
            ).resolve()
            if self.root_only and self.project != self.root:
                raise GitError(
                    "Start the server at the repository root, "
                    "not a subdirectory."
                )
            if not self.project.is_relative_to(self.root):
                raise GitError(
                    "The selected project is outside the Git worktree."
                )
            if action in ("init", "clone"):
                raise GitError("This project is already in a Git repository.")
        elif "not a git repository" not in found.warning:
            raise GitError(found.warning or "Cannot open this Git worktree.")
        elif action not in ("status", "init", "clone"):
            raise GitError("The selected project is not in a Git repository.")

    def _git(self, *args, **options) -> Result:
        return git_process.command(
            self.root, args, self._budget, git_process.OutputPolicy(**options)
        )

    def _write(self, *args) -> dict:
        result = self._git(*args, allow_truncated=True, limit=65536)
        message = "\n".join(
            filter(None, (redact(result.text.strip()), result.warning))
        )
        return {"message": message or "Git operation completed."}

    def _path(self, path: str) -> str:
        if (
            not path
            or "\0" in path
            or Path(path).is_absolute()
            or any(_illegal_part(part) for part in path.split("/"))
            or (os.name == "nt" and ("\\" in path or ":" in path))
        ):
            raise GitError("Choose a file relative to the repository root.")
        parent = (self.root / path).parent
        if parent.resolve() != parent:
            raise GitError("The path crosses a symbolic link.")
        return path

    def _commit_id(self, ref: str) -> str:
        found = self._git(
            "rev-parse",
            "--verify",
            "--quiet",
            "--end-of-options",
            _name(ref) + "^{commit}",
            accepted=(0, 1),
        )
        if found.code:
            raise GitError(f"Commit not found: {ref}")
        return found.text.strip()

    def _has_head(self) -> bool:
        return (
            self._git(
                "rev-parse", "--verify", "--quiet", "HEAD", accepted=(0, 1)
            ).code
            == 0
        )

    def _operation(self) -> str:
        path = self._git("rev-parse", "--absolute-git-dir").data.removesuffix(
            b"\n"
        )
        folder = Path(os.fsdecode(path))
        for marker, action in (
            ("rebase-merge", "rebase"),
            ("rebase-apply", "rebase"),
            ("MERGE_HEAD", "merge"),
            ("CHERRY_PICK_HEAD", "cherry-pick"),
            ("REVERT_HEAD", "revert"),
        ):
            if (folder / marker).exists():
                return action
        return ""

    def _validate_ref(self, name: str, kind: str = "heads") -> str:
        if _name(name) == "HEAD":
            raise GitError("Choose a name other than HEAD.")
        check = self._git(
            "check-ref-format", f"refs/{kind}/{name}", accepted=(0, 1)
        )
        if check.code:
            raise GitError("Invalid Git reference name.")
        return name

    @staticmethod
    def _stash(name: str) -> str:
        if not re.fullmatch(r"stash@\{[0-9]+\}", name):
            raise GitError("Choose a stash from the list.")
        return name
