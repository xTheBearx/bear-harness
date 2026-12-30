"""Manage branches, tags, remotes and stashes."""

from __future__ import annotations

from .git_process import GitError, redact
from .git_worktree import Worktree, _name, _url


class References(Worktree):
    """Validate refs and remote destinations before changing them."""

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
