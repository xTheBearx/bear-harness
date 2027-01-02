"""Turn what an outside agent wants to do into a request for an approval.

It is judged like the same thing done by any other agent, so the user and the
leads see one kind of request. What cannot be read is for the user alone.
"""

from __future__ import annotations

from pathlib import Path

from .approvals import Ask, kind_of_command, kind_of_edit, unseen
from .outside_talk import COMMAND, EDIT, OTHER, READ, WEB, Act, Diff
from .tools import MAX_FILE, ProjectTools, ToolError, is_secret

# Of several files, the one that fewest may decide about counts.
ORDER = ("user", "outside", "secret", "edit")
VERBS = {EDIT: "Change", COMMAND: "Run", READ: "Read", WEB: "Open"}


def _place(path: str, files: ProjectTools) -> tuple[Path, Path | None]:
    """A file, and where it is in the folder of the agent. None: outside."""
    full = (files.root / path).resolve()
    inside = full.is_relative_to(files.root)
    return full, full.relative_to(files.root) if inside else None


def shown(path: str, files: ProjectTools) -> str:
    full, rel = _place(path, files)
    return rel.as_posix() if rel else str(full)


def describe(act: Act, files: ProjectTools) -> str:
    """One line for the list of what the agent did."""
    if act.kind == COMMAND:
        what = " ".join((act.command or act.title).split())[:80]
    elif act.paths:
        what = ", ".join(shown(p, files) for p in act.paths[:3])
        what += f" and {len(act.paths) - 3} more" * (len(act.paths) > 3)
    elif act.kind == READ and act.title:
        return act.title[:80]  # "List files", in its own words
    elif act.kind == OTHER:
        what = act.title[:80]
    else:
        what = " ".join((act.detail or act.title).split())[:80]
    verb = VERBS.get(act.kind, "Use")
    return f"{verb} {what}"


def text_of(path: Path) -> str | None:
    """What is in a file now. None if it is not there or not readable."""
    try:
        if path.stat().st_size > MAX_FILE:
            return None
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None  # the request then shows the changes alone


def whole_change(path: Path, diffs: list[Diff]) -> tuple[str, str] | None:
    """The file before and after, if that can be worked out."""
    before = text_of(path)
    if before is None and path.exists():
        return None
    after = before or ""
    for diff in diffs:
        after = _applied(after, diff)
        if after is None:
            return None
    return before or "", after


def _applied(text: str, diff: Diff) -> str | None:
    """None if it is not clear which place changes."""
    old, new = diff.old or "", diff.new
    if not old or old == text:
        return new
    if "\r\n" in text and old not in text:
        old, new = (t.replace("\n", "\r\n") for t in (old, new))
    return text.replace(old, new) if _clear(text, old, diff.every) else None


def _clear(text: str, old: str, every: bool) -> bool:
    return text.count(old) == 1 or (every and old in text)


def _changes(diffs: list[Diff]) -> str:
    """Several changes as text, where no file can be shown side by side."""
    out = []
    for diff in diffs:
        out.append(diff.path)
        out += [f"- {line}" for line in (diff.old or "").splitlines()]
        out += [f"+ {line}" for line in diff.new.splitlines()]
    return "\n".join(out)


def _kind(path: str, text: str, files: ProjectTools) -> str:
    full, rel = _place(path, files)
    if not rel:
        # What Bear Harness saved is outside too, and for the user alone.
        own = kind_of_edit(full, Path(full.name), text) == "user"
        return "user" if own else "outside"
    if ".git" in (part.casefold() for part in rel.parts):
        return "user"
    return kind_of_edit(full, rel, text)


def _edit(act: Act, files: ProjectTools) -> Ask:
    paths = list(dict.fromkeys([d.path for d in act.diffs] + act.paths))
    kind = _kind_of_all(act, paths, files)
    title, change = f"Change {len(paths)} files", None
    if len(paths) == 1:
        title, change = _one_file(paths[0], act.diffs, files)
    where = ", outside its folder" if kind == "outside" else files.where
    always = "edit in copy" if files.where else "edit"
    return Ask(
        f"{title}{where}?",
        "" if change else _changes(act.diffs) or act.detail or act.title,
        always if kind == "edit" else "",
        change,
        kind,
    )


def _one_file(path: str, diffs: list[Diff], files: ProjectTools) -> tuple:
    """What to say of an edit, and the file before and after it."""
    full = _place(path, files)[0]
    both = whole_change(full, diffs) if diffs else None
    verb = "Change" if full.exists() else "Create"
    return f"{verb} {shown(path, files)}", (full, *both) if both else None


def _kind_of_all(act: Act, paths: list[str], files: ProjectTools) -> str:
    if not act.diffs or not all(paths):
        return "user"  # nobody can see what it would do
    kinds = set()
    for path in paths:
        text = "".join(d.new for d in act.diffs if d.path == path)
        kinds.add(_kind(path, text, files))
    return next((k for k in ORDER if k in kinds), "user")


def _command(act: Act, files: ProjectTools) -> Ask:
    kind = kind_of_command(act.command, files.root) if act.command else "user"
    if act.folder and not _place(act.folder, files)[1]:
        kind = kind if kind in ("user", "git", "secret") else "outside"
    detail = "\n\n".join(filter(None, (act.command or act.title, act.detail)))
    return Ask(f"Run this command{files.where}?", detail, kind=kind)


def _read(act: Act, files: ProjectTools) -> Ask | None:
    """Files of the project can be read without more ado, like by any other
    agent, if they hold no secrets."""
    outside, secret = [], []
    for path in act.paths:
        rel = _place(path, files)[1]
        if not rel:
            outside.append(shown(path, files))
        elif is_secret(rel):
            secret.append(shown(path, files))
    if outside:
        names = ", ".join(outside)
        return Ask(f"Read {names}, outside its folder?", kind="outside")
    if secret:
        names = ", ".join(secret)
        return Ask(f"Read {names}? It may hold secrets.", kind="secret")
    return None


def judge(act: Act, files: ProjectTools) -> Ask | None:
    """Returns None for what needs no approval."""
    try:
        if act.kind == READ:
            return _read(act, files)
        if act.kind == EDIT:
            return _edit(act, files)
        if act.kind == COMMAND:
            return _command(act, files)
    except (OSError, ValueError, ToolError):
        pass  # a path that no file can have
    if act.kind == WEB:
        kind = "user" if unseen(act.detail) else "outside"
        return Ask("Let it use the web?", act.detail or act.title, kind=kind)
    return Ask(f"Let it use {act.title}?", act.detail)
