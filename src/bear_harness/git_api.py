"""Shared, synchronous Git operations for the desktop and local MCP server."""

from __future__ import annotations

import hashlib
import inspect
import os
import re
import stat
import threading
import time
from pathlib import Path

from . import git_process
from .file_io import write_bytes
from .git_process import GitError, Result, redact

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
_LOG = "%H%x00%h%x00%P%x00%an%x00%aI%x00%s%x00%D"
_COMMIT_KEYS = ("hash", "short", "parents", "author", "date", "subject", "refs")
_CONFLICT_LIMIT = 2 * 1024 * 1024


def _check_args(options: dict) -> None:
    for key, value in options.items():
        if key in _BOOL:
            valid = type(value) is bool
        elif key in ("skip", "limit"):
            valid = type(value) is int
        elif key == "paths":
            valid = isinstance(value, list) and all(
                isinstance(p, str) for p in value
            )
        elif key == "text" and value is None:
            continue
        else:
            valid = isinstance(value, str) and "\0" not in value
        if not valid:
            raise GitError(f"Invalid value for {key}.")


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


def _status(data: bytes, result: dict) -> None:
    records = iter(_records(data))
    for record in records:
        if record.startswith(b"# "):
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


class Repository:
    """Find the owning worktree on each call without changing directories."""

    def __init__(self, project: Path, *, root_only: bool = False):
        self.root_only = root_only
        self.project = Path(project).resolve()
        self.root = self.project
        self._cancelled = threading.Event()
        self._busy = threading.Lock()

    def cancel(self) -> None:
        self._cancelled.set()

    def run(self, action: str, **kwargs) -> dict:
        if not self._busy.acquire(blocking=False):
            raise GitError("Another Git operation is running.")
        try:
            self._cancelled.clear()
            if not isinstance(action, str) or not re.fullmatch(
                "[a-z_]+", action
            ):
                raise GitError("Unknown Git action.")
            method = getattr(self, "_do_" + action, None)
            if method is None:
                raise GitError("Unknown Git action.")
            try:
                inspect.signature(method).bind(**kwargs)
            except TypeError as exc:
                raise GitError(
                    f"Invalid arguments for {action}. {exc}"
                ) from exc
            _check_args(kwargs)
            timeout = (
                git_process.NETWORK_TIMEOUT
                if action in _NETWORK
                else git_process.TIMEOUT
            )
            self._deadline = time.monotonic() + timeout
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
                    raise GitError(
                        "This project is already in a Git repository."
                    )
            elif "not a git repository" not in found.warning:
                raise GitError(
                    found.warning or "Cannot open this Git worktree."
                )
            elif action not in ("status", "init", "clone"):
                raise GitError(
                    "The selected project is not in a Git repository."
                )
            return method(**kwargs)
        except (OSError, ValueError) as exc:
            raise GitError(redact(str(exc))) from exc
        finally:
            self._busy.release()

    def _git(self, *args, **kwargs) -> Result:
        return git_process.command(
            self.root, args, self._cancelled, self._deadline, **kwargs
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
            or any(
                p in ("", ".", "..") or p.casefold() == ".git"
                for p in path.split("/")
            )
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

    def _do_log(
        self,
        limit: int = 100,
        skip: int = 0,
        ref: str = "HEAD",
        path: str = "",
        all_branches: bool = False,
    ) -> dict:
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
        fields = [
            item.decode("utf-8", "replace") for item in _records(result.data)
        ]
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
        args = ["--no-ext-diff", "--no-textconv", "--patch"]
        accepted = (0,)
        if mode == "untracked":
            if not files or _records(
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
            args = ["diff", "--no-index", *args, "--", "/dev/null", path]
            accepted = (0, 1)
        elif mode == "stash":
            if path:
                raise GitError("View a stash without a file filter.")
            args = [
                "stash",
                "show",
                "--include-untracked",
                *args,
                self._stash(ref),
            ]
        elif mode == "commit":
            args = [
                "show",
                "--format=",
                "--diff-merges=first-parent",
                *args,
                self._commit_id(ref),
                "--",
                *files,
            ]
        elif mode in ("staged", "worktree"):
            args = [
                "diff",
                *args,
                *(["--cached"] if mode == "staged" else []),
                "--",
                *files,
            ]
        else:
            raise GitError("Unknown diff mode.")
        result = self._git(
            *args,
            accepted=accepted,
            limit=git_process.DIFF_LIMIT,
            allow_truncated=True,
        )
        return {"text": result.text, "truncated": result.truncated}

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

    def _refs(self, *prefixes: str):
        fields = "%00".join(
            f"%({name})"
            for name in (
                "refname",
                "HEAD",
                "objectname",
                "subject",
                "upstream:short",
                "symref",
            )
        )
        result = self._git("for-each-ref", f"--format={fields}", *prefixes)
        for row in result.text.split("\n"):
            if row:
                name, active, oid, subject, upstream, symbolic = row.split("\0")
                if not symbolic:
                    yield name, active == "*", oid, subject, upstream

    def _do_branches(self) -> dict:
        branches = []
        for ref, active, oid, subject, upstream in self._refs(
            "refs/heads", "refs/remotes"
        ):
            remote = ref.startswith("refs/remotes/")
            branches.append(
                dict(
                    name=ref.split("/", 2)[2],
                    current=active,
                    remote=remote,
                    hash=oid,
                    subject=subject,
                    upstream=upstream,
                )
            )
        return {"branches": branches}

    def _do_tags(self) -> dict:
        return {
            "tags": [
                dict(
                    name=ref.removeprefix("refs/tags/"),
                    hash=oid,
                    subject=subject,
                )
                for ref, _, oid, subject, _ in self._refs("refs/tags")
            ]
        }

    def _validate_ref(self, name: str, kind: str = "heads") -> str:
        if _name(name) == "HEAD":
            raise GitError("Choose a name other than HEAD.")
        check = self._git(
            "check-ref-format", f"refs/{kind}/{name}", accepted=(0, 1)
        )
        if check.code:
            raise GitError("Invalid Git reference name.")
        return name

    def _do_branch_create(
        self, name: str, start: str = "", switch: bool = False
    ) -> dict:
        args = ["switch", "-c"] if switch else ["branch"]
        return self._write(
            *args,
            self._validate_ref(name),
            *([self._commit_id(start)] if start else []),
        )

    def _do_branch_switch(self, name: str) -> dict:
        self._validate_ref(name)
        for branch in self._do_branches()["branches"]:
            if branch["name"] == name:
                if branch["remote"]:
                    return self._write(
                        "switch", "--track", "refs/remotes/" + name
                    )
                return self._write("switch", "--no-guess", name)
        raise GitError("Choose an existing branch.")

    def _do_branch_delete(self, name: str) -> dict:
        return self._write("branch", "-d", "--", self._validate_ref(name))

    def _do_branch_rename(self, name: str, new_name: str) -> dict:
        return self._write(
            "branch",
            "-m",
            "--",
            self._validate_ref(name),
            self._validate_ref(new_name),
        )

    def _do_tag_create(
        self, name: str, ref: str = "HEAD", message: str = ""
    ) -> dict:
        args = ["-a", "-m", message] if message else []
        return self._write(
            "tag",
            *args,
            "--",
            self._validate_ref(name, "tags"),
            self._commit_id(ref),
        )

    def _do_tag_delete(self, name: str) -> dict:
        return self._write("tag", "-d", "--", self._validate_ref(name, "tags"))

    def _remote_names(self) -> list[str]:
        return self._git("remote").text.splitlines()

    def _remote(self, name: str) -> str:
        if _name(name) not in self._remote_names():
            raise GitError("Choose a configured remote.")
        return name

    def _urls(self, name: str, push: bool = False) -> list[str]:
        result = self._git(
            "remote",
            "get-url",
            *(["--push"] if push else []),
            "--all",
            _name(name),
        )
        return [redact(url) for url in result.text.splitlines()]

    def _do_remotes(self) -> dict:
        remotes = []
        for name in self._remote_names():
            urls, push = self._urls(name), self._urls(name, True)
            remotes.append(
                dict(
                    name=name,
                    url=urls[0] if urls else "",
                    urls=urls,
                    push_url=push[0] if push else "",
                    push_urls=push,
                )
            )
        return {"remotes": remotes}

    def _do_remote_add(self, name: str, url: str) -> dict:
        return self._write(
            "remote", "add", self._validate_ref(name, "remotes"), _url(url)
        )

    def _do_remote_remove(self, name: str) -> dict:
        return self._write("remote", "remove", self._remote(name))

    def _do_remote_set_url(self, name: str, url: str) -> dict:
        return self._write("remote", "set-url", self._remote(name), _url(url))

    def _do_fetch(self, remote: str = "", prune: bool = False) -> dict:
        return self._write(
            "fetch",
            *(["--prune"] if prune else []),
            self._remote(remote) if remote else "--all",
        )

    def _tracking(self, remote: str, branch: str) -> tuple[str, str]:
        current = self._git(
            "symbolic-ref", "--quiet", "--short", "HEAD", accepted=(0, 1)
        ).text.strip()
        if current:
            info = self._git(
                "for-each-ref",
                "--format=%(upstream:remotename)%00%(upstream:remoteref)",
                "refs/heads/" + current,
            ).text.rstrip("\n")
            origin, _, upstream = info.partition("\0")
            remote = remote or origin
            if origin == remote and not branch:
                branch = upstream.removeprefix("refs/heads/")
        return self._remote(remote or "origin"), self._validate_ref(
            branch or current
        )

    def _do_pull(
        self, remote: str = "", branch: str = "", rebase: bool = False
    ) -> dict:
        remote, branch = self._tracking(remote, branch)
        return self._write(
            "pull",
            "--rebase" if rebase else "--no-rebase",
            "--no-edit",
            remote,
            "refs/heads/" + branch,
        )

    def _do_push(
        self,
        remote: str = "",
        branch: str = "",
        set_upstream: bool = False,
        tags: bool = False,
    ) -> dict:
        if tags and (branch or set_upstream):
            raise GitError("Push tags separately from a branch.")
        remote, destination = self._tracking(
            remote, branch or ("tags" if tags else "")
        )
        if len(self._urls(remote, True)) != 1:
            raise GitError("Choose a remote with a single push address.")
        if tags:
            return self._write("push", "--tags", remote)
        source = (
            "refs/heads/" + self._validate_ref(branch) if branch else "HEAD"
        )
        return self._write(
            "push",
            *(["--set-upstream"] if set_upstream else []),
            remote,
            f"{source}:refs/heads/{destination}",
        )

    @staticmethod
    def _stash(name: str) -> str:
        if not re.fullmatch(r"stash@\{[0-9]+\}", name):
            raise GitError("Choose a stash from the list.")
        return name

    def _do_stashes(self) -> dict:
        data = self._git("stash", "list", "--format=%gd%x00%H%x00%gs").text
        return {
            "stashes": [
                dict(
                    zip(("name", "hash", "subject"), s.split("\0"), strict=True)
                )
                for s in data.split("\n")
                if s
            ]
        }

    def _do_stash_save(
        self, message: str = "", include_untracked: bool = False
    ) -> dict:
        return self._write(
            "stash",
            "push",
            *(["--include-untracked"] if include_untracked else []),
            *(["-m", message] if message else []),
        )

    def _do_stash_apply(self, name: str = "stash@{0}") -> dict:
        return self._write("stash", "apply", self._stash(name))

    def _do_stash_pop(self, name: str = "stash@{0}") -> dict:
        return self._write("stash", "pop", self._stash(name))

    def _do_stash_drop(self, name: str = "stash@{0}") -> dict:
        return self._write("stash", "drop", self._stash(name))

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
                    self._cancelled.is_set()
                    or time.monotonic() >= self._deadline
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

        def content(key, data, binary):
            if data is None:
                return
            if not binary and b"\0" not in data:
                try:
                    result[key] = data.decode("utf-8")
                    return
                except UnicodeDecodeError:
                    pass
            result[key] = ""
            result["binary"] = True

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
                content(key, b"", True)
            else:
                content(key, self._git("cat-file", "blob", oid).data, False)
        content("working", *self._working_copy(self.root / path, version))
        result["version"] = version.hexdigest()
        return result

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
