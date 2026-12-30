"""Read repository status, revision history and file differences."""

from __future__ import annotations

import os
from dataclasses import dataclass

from . import git_process
from .git_process import GitError
from .git_worktree import Worktree, _records

_LOG = "%H%x00%h%x00%P%x00%an%x00%aI%x00%s%x00%D"
_COMMIT_KEYS = ("hash", "short", "parents", "author", "date", "subject", "refs")


@dataclass(frozen=True)
class LogQuery:
    """Page through commit history, optionally for one file or across all
    branches."""

    limit: int = 100
    skip: int = 0
    ref: str = "HEAD"
    path: str = ""
    all_branches: bool = False


def _branch(record: bytes, result: dict) -> None:
    _, key, value = record.decode("utf-8", "replace").split(" ", 2)
    if key == "branch.oid" and value != "(initial)":
        result["head"] = value
    elif key == "branch.head" and value != "(detached)":
        result["branch"] = value
    elif key == "branch.upstream":
        result["upstream"] = value
    elif key == "branch.ab":
        ahead, behind = value.split()
        result.update(ahead=int(ahead), behind=-int(behind))


def _status(data: bytes, result: dict) -> None:
    records = iter(_records(data))
    for record in records:
        if record.startswith(b"# "):
            _branch(record, result)
            continue
        kind = record[:1]
        if kind == b"?":
            path, xy = record[2:], "??"
        elif kind in (b"1", b"2", b"u"):
            fields = record.split(b" ", {b"1": 8, b"2": 9, b"u": 10}[kind])
            path, xy = fields[-1], fields[1].decode().replace(".", " ")
        else:
            continue
        result["entries"].append(
            dict(
                path=os.fsdecode(path),
                index=xy[0],
                worktree=xy[1],
                conflict=kind == b"u",
                original=os.fsdecode(next(records)) if kind == b"2" else "",
            )
        )


def _commits(data: bytes) -> dict:
    fields = [item.decode("utf-8", "replace") for item in _records(data)]
    commits = []
    for start in range(0, len(fields), len(_COMMIT_KEYS)):
        item = dict(
            zip(
                _COMMIT_KEYS,
                fields[start : start + len(_COMMIT_KEYS)],
                strict=True,
            )
        )
        item["parents"] = item["parents"].split()
        commits.append(item)
    return {"commits": commits}


_PATCH = ("--no-ext-diff", "--no-textconv", "--patch")


class History(Worktree):
    """Read Git's structured records using literal paths and verified refs."""

    def _do_status(self) -> dict:
        result = dict(
            is_repo=self._is_repo,
            root=str(self.root),
            branch="",
            upstream="",
            ahead=0,
            behind=0,
            operation="",
            entries=[],
            head="",
        )
        if self._is_repo:
            _status(
                self._git(
                    "status",
                    "--porcelain=v2",
                    "-z",
                    "--branch",
                    "--untracked-files=all",
                ).data,
                result,
            )
            result["operation"] = self._operation()
        return result

    def _do_log(self, **options) -> dict:
        query = LogQuery(**options)
        limit, skip = query.limit, query.skip
        ref, path, all_branches = query.ref, query.path, query.all_branches
        if not 1 <= limit <= 1000 or not 0 <= skip <= 100_000_000:
            raise GitError("Choose 1 to 1000 commits and a nonnegative offset.")
        if ref == "HEAD" and not all_branches and not self._has_head():
            return {"commits": []}
        revision = "--all" if all_branches else self._commit_id(ref)
        result = self._git(
            "log",
            "--no-show-signature",
            "--decorate=short",
            "-z",
            f"--format={_LOG}",
            f"--max-count={limit}",
            f"--skip={skip}",
            revision,
            "--",
            *([self._path(path)] if path else []),
        )
        return _commits(result.data)

    def _do_show(self, ref: str = "HEAD") -> dict:
        commit = self._commit_id(ref)
        item = self._do_log(limit=1, ref=commit)["commits"][0]
        item["message"] = self._git(
            "log", "--no-show-signature", "-1", "--format=%B", commit, "--"
        ).text.rstrip()
        data = self._git(
            "diff-tree",
            "--root",
            "-r",
            "--name-only",
            "--no-commit-id",
            "-z",
            *item["parents"][:1],
            commit,
            "--",
        ).data
        return {
            "commit": item,
            "files": [os.fsdecode(p) for p in _records(data)],
        }

    def _do_diff(
        self, mode: str = "worktree", path: str = "", ref: str = "HEAD"
    ) -> dict:
        files = [self._path(path)] if path else []
        if mode == "untracked":
            args = self._untracked(path)
        elif mode == "stash":
            if path:
                raise GitError("View a stash without a file filter.")
            args = [
                "stash",
                "show",
                "--include-untracked",
                *_PATCH,
                self._stash(ref),
            ]
        elif mode == "commit":
            args = self._commit_diff(ref, files)
        elif mode in ("staged", "worktree"):
            index = ["--cached"] if mode == "staged" else []
            args = ["diff", *_PATCH, *index, "--", *files]
        else:
            raise GitError("Unknown diff mode.")
        return self._patch(args, mode == "untracked")

    def _untracked(self, path: str) -> list[str]:
        if not path or _records(
            self._git(
                "ls-files",
                "--others",
                "--exclude-standard",
                "-z",
                "--",
                path,
            ).data
        ) != [os.fsencode(path)]:
            raise GitError("Choose an untracked file.")
        return ["diff", "--no-index", *_PATCH, "--", "/dev/null", path]

    def _patch(self, args, untracked):
        accepted = (0, 1) if untracked else (0,)
        result = self._git(
            *args,
            accepted=accepted,
            limit=git_process.DIFF_LIMIT,
            allow_truncated=True,
        )
        return {"text": result.text, "truncated": result.truncated}

    def _commit_diff(self, ref: str, files: list[str]) -> list[str]:
        return [
            "show",
            "--format=",
            "--diff-merges=first-parent",
            *_PATCH,
            self._commit_id(ref),
            "--",
            *files,
        ]
