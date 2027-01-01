"""What an agent asks for before it acts, and what kind of thing that is.

The kind says who may decide. What is not clearly one of the others is for the
user alone, so a mistake here never gives a lead more than it should have.
"""

from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from .sites import home
from .tool_search import is_secret

# The kinds of requests. Only these can go to a lead at all.
KINDS = {
    "edit": "Edit",
    "command": "Command",
    "git": "Git",
    "secret": "Secret file",
    "outside": "Outside the project",
    "user": "For you",
}


@dataclass(frozen=True)
class Ask:
    title: str
    detail: str = ""
    always_key: str = ""  # of what "allow all this session" counts for
    change: tuple[Path, str, str] | None = None  # file, text before, after
    kind: str = "user"


@dataclass(frozen=True)
class Verdict:
    refusal: str | None  # None allows
    by: str = ""  # the lead that decided; empty for the user
    reason: str = ""


_GIT_READS = {
    *("status", "log", "diff", "show", "blame", "ls-files", "rev-parse"),
    *("describe", "shortlog"),
}
_GIT_ACTS = re.compile(r"--(?:output|ext-diff|textconv|exec|upload-pack)\b")
# Text that stands for other text, so that what runs cannot be read.
_HIDES = re.compile(
    r"[`$%!^]|<\(|<<|\w[\"']+\w|[\"']{2}\w|\\\w"
    r"|\b(?:eval|base64|exec|source|alias)\b",
    re.IGNORECASE,
)
_HIDES_NT = re.compile(_HIDES.pattern.replace(r"|\\\w", ""), re.IGNORECASE)
_SHELLS = r"(?:python[\d.]*|py|node|deno|bun|perl|ruby|php|lua|osascript|pwsh"
_SHELLS += r"|powershell|cmd|bash|dash|zsh|fish|ksh|sh|awk|gawk)(?:\.exe)?"
_INLINE = re.compile(
    rf"(?:^|[\s;&|(/\\]){_SHELLS}\s(?:[^;&|\n]*\s)?[-/](?:\w*[cerk]\w*|-eval"
    rf"|-command|-print)\b|\|\s*{_SHELLS}\b|\b(?:g?awk|sed)\b.*\bsystem\b",
    re.IGNORECASE,
)
_NET = {
    *("curl", "wget", "ssh", "scp", "sftp", "rsync", "ftp", "nc", "ncat"),
    *("telnet", "socat", "gh", "glab", "hub", "aws", "gcloud", "az", "docker"),
    *("podman", "kubectl", "helm", "terraform", "npx", "uvx", "pipx", "mail"),
    *("sudo", "su", "doas", "runas", "start-process", "invoke-webrequest"),
    *("iwr", "irm", "invoke-restmethod", "certutil", "bitsadmin", "crontab"),
    *("at", "schtasks", "systemctl", "launchctl", "reg", "ssh-keygen"),
    "http.server",
}
_PACKAGES = {
    *("npm", "pnpm", "yarn", "bun", "pip", "pip3", "uv", "poetry", "conda"),
    *("cargo", "gem", "go", "dotnet", "nuget", "twine", "mvn", "gradle"),
    *("apt", "apt-get", "dnf", "yum", "brew", "choco", "winget", "composer"),
}
_FETCHES = {
    *("install", "add", "ci", "i", "get", "update", "upgrade", "publish"),
    *("push", "upload", "login", "download", "fetch", "deploy", "sync", "dlx"),
    *("exec", "x", "create", "init", "restore"),
}
_SHOWS_ALL = {"env", "printenv", "set", "export", "history"}
_ABOVE = re.compile(r"(?:^|[\s\"'=/\\<>,:(])\.\.(?=$|[\s\"'/\\;&|)])")
_ROOTED = re.compile(r"(?:^|[\s\"'=<>,:(])([~/][^\s\"';&|<>)]*)")
_DRIVE = re.compile(r"(?:^|[\s\"'=<>,(])([A-Za-z]:[^\s\"';&|<>)]*|\\\\\S+)")


def unseen(text: str) -> bool:
    """Whether it has characters that do not show, or that turn text around,
    so that it reads differently from what it is."""
    return any(
        unicodedata.category(c) in ("Cc", "Cf", "Co", "Cs")
        for c in text
        if c not in "\n\t\r"
    )


def kind_of_edit(full: Path, rel: Path, text: str) -> str:
    if unseen(text) or unseen(str(rel)) or full.is_relative_to(_own_folder()):
        return "user"  # the settings of agents are theirs to change, not ours
    return "secret" if is_secret(rel) else "edit"


def _own_folder() -> Path:
    return home().resolve()


def kind_of_command(command: str, root: Path) -> str:
    """Looks at what is written. What a script does when it runs cannot be
    known here."""
    if _unclear(command):
        return "user"
    words = [w for w in re.split(r"[\s;&|()<>\"'=,]+", command) if w]
    if _writes_git(command, words):
        return "git"
    if _shows_secret(words):
        return "secret"
    if _goes_outside(command, words, root):
        return "outside"
    return "command"


def _unclear(command: str) -> bool:
    """Whether it hides what runs, or touches what Bear Harness saved."""
    hides = _HIDES_NT if os.name == "nt" else _HIDES
    own = (_own_folder().name.casefold(), "bear_harness_home")
    return bool(
        unseen(command)
        or hides.search(command)
        or _INLINE.search(command)
        or any(name in command.casefold() for name in own)
    )


def _program(word: str) -> str:
    name = re.split(r"[/\\]", word)[-1].casefold()
    return re.sub(r"\.(?:exe|cmd|bat|ps1)$", "", name)


def _writes_git(command: str, words: list[str]) -> bool:
    """Whether Git is used for more than looking."""
    for place, word in enumerate(words):
        name = _program(word)
        if name.startswith("git-") or ".git" in re.split(r"[/\\]", word):
            return True
        if name == "git":
            action = words[place + 1] if place + 1 < len(words) else ""
            if action not in _GIT_READS or _GIT_ACTS.search(command):
                return True
    return False


def _shows_secret(words: list[str]) -> bool:
    return any(
        is_secret(Path(w.replace("\\", "/")))
        or (re.search(r"[*?\[{]", w) and re.search(r"(?:^|/)[.{]", w))
        for w in words
    ) or any(_program(w) in _SHOWS_ALL for w in words)


def _goes_outside(command: str, words: list[str], root: Path) -> bool:
    names = {_program(w) for w in words}
    if names & _NET or (names & _PACKAGES and names & _FETCHES):
        return True
    if "://" in command or _ABOVE.search(command):
        return True
    rooted = _DRIVE if os.name == "nt" else _ROOTED
    return any(not _inside(path, root) for path in rooted.findall(command))


def _inside(path: str, root: Path) -> bool:
    if path in ("/dev/null", "/"):
        return path != "/"
    return not path.startswith("~") and Path(path).is_relative_to(root)
