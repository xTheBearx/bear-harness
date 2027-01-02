"""Snapshot conflict stages and apply versioned file resolutions."""

from __future__ import annotations

import hashlib
import os
import stat
import time
from pathlib import Path

from .file_io import write_bytes
from .git_process import GitError
from .git_worktree import Worktree, _records

_CONFLICT_LIMIT = 2 * 1024 * 1024


def _content(result: dict, key: str, data: bytes | None, binary: bool):
    if data is None:
        return
    if not binary and b"\0" not in data:
        try:
            result[key] = data.decode("utf-8")
            return
        except UnicodeDecodeError:
            pass  # it is no text, so it counts as binary
    result[key] = ""
    result["binary"] = True


class ConflictFiles(Worktree):
    """Tie each resolution to its index entries and working file bytes."""

    def _working_copy(self, path: Path, version) -> tuple[bytes | None, bool]:
        try:
            info = path.lstat()
        except FileNotFoundError:
            version.update(b"missing")
            return None, False
        version.update(str(info.st_mode).encode() + b"\0")
        if stat.S_ISLNK(info.st_mode):
            version.update(os.fsencode(os.readlink(path)))
            return b"", True
        if not stat.S_ISREG(info.st_mode):
            raise GitError(
                "Open this conflict in Git. "
                "Only individual files are supported."
            )
        data = bytearray()
        with path.open("rb") as stream:
            while chunk := stream.read(65536):
                if (
                    self._budget.cancel.is_set()
                    or time.monotonic() >= self._budget.deadline
                ):
                    raise GitError(
                        "Reading the conflict was cancelled or timed out."
                    )
                version.update(chunk)
                if len(data) <= _CONFLICT_LIMIT:
                    data.extend(chunk)
        return bytes(data), len(data) > _CONFLICT_LIMIT

    def _do_conflict(self, path: str) -> dict:
        stages = self._git(
            "ls-files", "--unmerged", "-z", "--", self._path(path)
        ).data
        if not stages:
            raise GitError(
                "This file is no longer conflicted. Refresh the changes."
            )
        version = hashlib.sha256(os.fsencode(self.root / path) + b"\0" + stages)
        result = dict(
            path=path,
            base=None,
            ours=None,
            theirs=None,
            working=None,
            binary=False,
        )
        self._read_stages(path, stages, result)
        _content(
            result, "working", *self._working_copy(self.root / path, version)
        )
        result["version"] = version.hexdigest()
        return result

    def _read_stages(self, path, stages, result):
        for record in _records(stages):
            metadata, _, filename = record.partition(b"\t")
            mode, oid, stage = metadata.decode("ascii").split()
            if os.fsdecode(filename) != path or mode == "160000":
                raise GitError(
                    "Choose a single conflicted file, "
                    "not a folder or submodule."
                )
            key = {"1": "base", "2": "ours", "3": "theirs"}[stage]
            if (
                mode == "120000"
                or int(self._git("cat-file", "-s", oid).text) > _CONFLICT_LIMIT
            ):
                _content(result, key, b"", True)
            else:
                _content(
                    result, key, self._git("cat-file", "blob", oid).data, False
                )

    def _do_resolve(
        self, path: str, choice: str, version: str, text: str | None = None
    ) -> dict:
        conflict = self._do_conflict(path)
        if version != conflict["version"]:
            raise GitError(
                "This conflict changed. Refresh and review the current file."
            )
        file = self.root / path
        if choice == "manual":
            if conflict["binary"] or text is None:
                raise GitError(
                    "Supply a complete text resolution for a text file."
                )
            file.parent.mkdir(parents=True, exist_ok=True)
            write_bytes(file, text.encode("utf-8"))
        elif choice == "delete" or (
            choice in ("ours", "theirs") and conflict[choice] is None
        ):
            file.unlink(missing_ok=True)
        elif choice in ("ours", "theirs"):
            self._git("checkout", "--" + choice, "--", path)
        elif choice != "mark":
            raise GitError("Choose how to resolve the conflict.")
        return self._write("add", "--all", "--", path)
