"""Look for a newer release, when the user asks for it."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import httpx2

from .debug import package_version

REPOSITORY = "xTheBearx/bear-harness"
RELEASES = f"https://github.com/{REPOSITORY}/releases"
LATEST = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"


@dataclass(frozen=True)
class Update:
    """What came of looking."""

    text: str
    newer: bool = False
    command: str = ""  # how this copy is brought up to date


def parts(version: str) -> tuple[int, ...]:
    """The numbers of v1.2.3. Raises ValueError for anything else."""
    return tuple(int(part) for part in version.strip().lstrip("v").split("."))


def _from_git() -> bool:
    return (Path(__file__).parents[2] / ".git").exists()


def look(address: str = LATEST) -> Update:
    """Ask GitHub, and nobody else. Raises ValueError if it did not work."""
    command = "git pull" if _from_git() else ""
    latest = _latest(address)
    if not latest:
        text = "No release has been published yet."
        if command:
            text += " This copy comes from Git, so it can still be brought up "
            text += "to date: close Bear Harness and run this in its folder."
        return Update(text, command=command)
    now = package_version()
    try:
        newer = parts(latest) > parts(now)
    except ValueError:
        raise ValueError(
            f"The newest release is {latest}. It cannot be compared with this "
            f"copy, {now}."
        ) from None
    if not newer:
        return Update(f"You have the newest release, v{now}.")
    how = (
        "This copy comes from Git. Close Bear Harness and run this in its "
        "folder."
        if command
        else "Get it from the download page."
    )
    name = f"v{latest.lstrip('v')}"
    return Update(f"{name} is there. You have v{now}. {how}", True, command)


def _latest(address: str) -> str:
    """The version of the newest release, or "" before there is one."""
    try:
        answer = httpx2.get(address, timeout=15)
    except httpx2.HTTPError as e:
        raise ValueError(
            "GitHub cannot be reached. Check the network and try again."
        ) from e
    if answer.status_code == 404:
        return ""
    try:
        answer.raise_for_status()
        return str(answer.json()["tag_name"]).strip()
    except (httpx2.HTTPError, ValueError, KeyError, TypeError) as e:
        raise ValueError(
            "GitHub answered, but not with a release. Try again later."
        ) from e
