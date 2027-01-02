"""Command labels and availability rules for the Git pane and menus."""

from __future__ import annotations

from dataclasses import dataclass

SECTIONS = ("Changes", "History", "Branches", "Tags", "Stashes", "Remotes")
ROW_ACTIONS = {
    "changes": {
        "stage": "Stage",
        "unstage": "Unstage",
        "stage_all": "Stage all",
    },
    "history": {"newer": "Newer", "more": "Earlier", "copy_hash": "Copy hash"},
    "branches": {"branch_create": "New…", "merge": "Merge…"},
    "tags": {"tag_create": "New…", "tag_delete": "Delete…"},
    "stashes": {
        "stash_save": "Stash…",
        "stash_apply": "Apply…",
        "stash_pop": "Pop…",
    },
    "remotes": {
        "remote_add": "Add…",
        "remote_set_url": "Edit…",
        "remote_remove": "Remove…",
    },
}
GROUPS = {
    "Repository": {
        "init": "Initialize…",
        "clone": "Clone…",
        "fetch": "Fetch…",
        "pull": "Pull…",
        "push": "Push…",
    },
    "Changes": {
        "stage": "Stage selected",
        "unstage": "Unstage selected",
        "stage_all": "Stage all",
        "unstage_all": "Unstage all",
        "discard": "Discard changes…",
        "open": "Open in Code",
        "commit": "Commit",
        "amend": "Amend last commit…",
    },
    "Branches": {
        "branch_create": "New branch…",
        "branch_switch": "Switch branch…",
        "branch_rename": "Rename branch…",
        "branch_delete": "Delete branch…",
        "merge": "Merge…",
        "rebase": "Rebase…",
    },
    "History": {
        "newer": "Newer commits",
        "more": "Earlier commits",
        "copy_hash": "Copy commit hash",
        "cherry_pick": "Cherry-pick…",
        "revert": "Revert…",
    },
    "Tags": {"tag_create": "New tag…", "tag_delete": "Delete tag…"},
    "Stashes": {
        "stash_save": "Stash changes…",
        "stash_apply": "Apply stash…",
        "stash_pop": "Pop stash…",
        "stash_drop": "Drop stash…",
    },
    "Remotes": {
        "remote_add": "Add remote…",
        "remote_set_url": "Change remote URL…",
        "remote_remove": "Remove remote…",
    },
    "In progress": {
        "continue": "Continue",
        "skip": "Skip commit…",
        "abort": "Abort…",
    },
}
TITLES = {
    key: title for group in GROUPS.values() for key, title in group.items()
}
TITLES.update(
    resolve="Stage resolution",
    refresh="Refresh",
    filter="Filter list",
    cancel="Cancel operation",
    output="Show Git output",
    sidebar="Show or hide list",
)
TITLES.update({section.lower(): section for section in SECTIONS})
SHORTCUTS = {"refresh": "F5", "filter": "Ctrl+F", "commit": "Ctrl+Return"}
LOCAL = {
    "stage",
    "unstage",
    "stage_all",
    "unstage_all",
    "commit",
    "amend",
    "fetch",
    "remote_add",
    "remote_remove",
    "remote_set_url",
    "tag_create",
    "tag_delete",
    "branch_rename",
    "branch_delete",
    "stash_drop",
    "push",
    "init",
}
DISABLED = {
    "commit": "Stage changes and enter a message to commit.",
    "stage": "Select unstaged or untracked files.",
    "unstage": "Select staged files.",
    "stage_all": "Save some changes and resolve any conflicts first.",
    "continue": "Nothing is in progress, or conflicts are left to resolve.",
    "open": "Select a single file to open in Code.",
    "more": "No earlier commits are available.",
    "newer": "This is the newest page of commits.",
    "copy_hash": "Select a commit to copy its hash.",
    "unstage_all": "Nothing is staged.",
    "discard": "Select changed files that are not staged.",
    "amend": "Make a commit first, and finish what is in progress.",
    "init": "This folder is in a Git repository already.",
    "clone": "This folder is in a Git repository already.",
    "stash_drop": "Save a stash first.",
    "abort": "Nothing is in progress.",
    "skip": "No rebase, cherry-pick or revert is in progress.",
    "output": "Run a Git command to see its output.",
    "fetch": "Add a remote to fetch updates.",
    "pull": "Add a remote to pull updates.",
    "push": "Add a remote and make a commit first.",
    "stash_apply": "Save a stash before applying changes.",
    "stash_pop": "Save a stash before restoring changes.",
    "tag_delete": "Create a tag first.",
    "remote_set_url": "Add a remote first.",
    "remote_remove": "Add a remote first.",
    "branch_switch": "Create a branch first.",
}
_COMMANDS = tuple(name for group in GROUPS.values() for name in group)


@dataclass(frozen=True)
class Activity:
    """Whether the pane can navigate, change the repository or start one."""

    active: bool
    busy: str
    writing: bool
    host_busy: bool
    editing: bool
    status: dict

    @property
    def browsing(self) -> bool:
        return (
            self.active
            and self.status.get("is_repo", False)
            and not self.writing
            and self.busy in ("", "preview")
        )

    @property
    def available(self) -> bool:
        return self.browsing and not self.host_busy

    @property
    def can_init(self) -> bool:
        return (
            self.active
            and bool(self.status)
            and not self.status.get("is_repo")
            and not self.busy
            and not self.host_busy
        )

    def reason(self) -> str:
        if self.busy:
            return "Wait for Git to finish."
        if self.host_busy:
            return "Wait for the assistant to finish."
        if self.editing:
            return "Stage or discard the edited result first."
        if not self.status.get("is_repo"):
            return "Open a Git repository first."
        return ""


@dataclass(frozen=True)
class Selection:
    """Selection and draft state captured before actions are updated."""

    keys: list[tuple[str, str]]
    mode: str
    offset: int
    has_message: bool
    amend: bool

    def navigation(self, data: dict) -> dict[str, bool]:
        history = self.mode == "history"
        return {
            "more": history and data.get("earlier", False),
            "newer": history and self.offset > 0,
            "copy_hash": history and bool(self.keys),
            "open": self.mode == "changes" and len(self.keys) == 1,
        }

    def changes(self, status: dict, conflict: bool) -> dict[str, bool]:
        kinds = {kind for kind, _ in self.keys}
        staged, working = _pending(status)
        can_commit = not conflict and not status.get("operation")
        return {
            "stage": bool(kinds) and kinds <= {"worktree", "untracked"},
            "unstage": kinds == {"staged"},
            "discard": kinds == {"worktree"},
            "stage_all": working and not conflict,
            "unstage_all": staged and not conflict,
            "commit": can_commit
            and self.has_message
            and (staged or self.amend),
            "amend": can_commit and bool(status.get("head")),
        }


def _pending(status: dict) -> tuple[bool, bool]:
    entries = status.get("entries", ())
    staged = any(
        e["index"].strip() and e["index"] != "?" and not e["conflict"]
        for e in entries
    )
    working = any(e["worktree"].strip() and not e["conflict"] for e in entries)
    return staged, working


def _repository_rules(status, data, conflict):
    operation = status.get("operation")
    has_remote = bool(data.get("remotes"))
    has_stash = bool(data.get("stashes"))
    return {
        "continue": bool(operation) and not conflict,
        "abort": bool(operation),
        "skip": operation in ("rebase", "cherry-pick", "revert"),
        "branch_switch": bool(data.get("branches"))
        and not operation
        and not conflict,
        "stash_pop": has_stash and not conflict,
        "stash_apply": has_stash and not conflict,
        "stash_drop": has_stash,
        "tag_delete": bool(data.get("tags")),
        "remote_remove": has_remote,
        "remote_set_url": has_remote,
        "fetch": has_remote,
        "pull": has_remote,
        "push": has_remote and bool(status.get("head")),
    }


def command_states(
    activity: Activity, selection: Selection, data: dict
) -> dict[str, bool]:
    """Compute each action once so a disabled button never flashes enabled."""
    status = activity.status
    can_run = activity.available and not activity.editing
    states = dict.fromkeys(_COMMANDS, can_run and not activity.busy)
    if can_run and activity.busy == "preview":
        # These two actions only need the current row, not a Git process.
        navigation = selection.navigation(data)
        for key in ("open", "copy_hash"):
            states[key] = navigation[key]
    elif can_run:
        conflict = any(e["conflict"] for e in status.get("entries", ()))
        states.update(selection.navigation(data))
        states.update(selection.changes(status, conflict))
        states.update(_repository_rules(status, data, conflict))
    states["init"] = states["clone"] = activity.can_init
    return states
