"""Run the Git command line without a shell or interactive terminal."""

from __future__ import annotations

import os
import re
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

OUTPUT_LIMIT = 8 * 1024 * 1024
DIFF_LIMIT = 1024 * 1024
TIMEOUT = 60
NETWORK_TIMEOUT = 180


class GitError(RuntimeError):
    """An error that can be reported to the caller."""


def redact(text: str) -> str:
    """Hide credentials and query strings echoed by remote commands."""
    text = re.sub(r"(?i)\b(https?://)[^/\s]+@", r"\1[redacted]@", text)
    text = re.sub(r"(://[^/\s:@]+:)[^/\s@]*@", r"\1[redacted]@", text)
    return re.sub(r"(://[^\s?#]+)[?#][^\s]*", r"\1[redacted]", text)


@dataclass
class Result:
    code: int
    data: bytes
    warning: str
    truncated: bool

    @property
    def text(self) -> str:
        return self.data.decode("utf-8", "replace")


def _capture(stream, buf: bytearray, limit: int) -> None:
    # Continue draining after the limit, or Git can block on a full pipe.
    with stream:
        while chunk := stream.read1(65536):
            if len(buf) <= limit:
                buf.extend(chunk[: limit + 1 - len(buf)])


def _stop(process: subprocess.Popen) -> None:
    try:
        if os.name == "nt":
            if process.poll() is None:
                subprocess.run(
                    ["taskkill", "/T", "/F", "/PID", str(process.pid)],
                    creationflags=subprocess.CREATE_NO_WINDOW,
                    timeout=3,
                    capture_output=True,
                )
        else:
            os.killpg(process.pid, signal.SIGTERM)
    except (OSError, subprocess.TimeoutExpired):
        pass  # it has ended, or is killed below
    try:
        process.wait(timeout=1)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


_LOCAL_ENV = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_COMMON_DIR",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_PREFIX",
    "GIT_NAMESPACE",
    "GIT_CEILING_DIRECTORIES",
    "GIT_CONFIG",
    "GIT_CONFIG_COUNT",
    "GIT_CONFIG_PARAMETERS",
    "GIT_DEFAULT_HASH",
    "GIT_INTERNAL_SUPER_PREFIX",
    "GIT_LITERAL_PATHSPECS",
    "GIT_GLOB_PATHSPECS",
    "GIT_NOGLOB_PATHSPECS",
    "GIT_ICASE_PATHSPECS",
)


def _environment(args: tuple[str, ...]) -> dict[str, str]:
    env = dict(os.environ)
    for name in _LOCAL_ENV:
        env.pop(name, None)
    env.update(
        GIT_TERMINAL_PROMPT="0",
        GIT_ASKPASS="false",
        GCM_INTERACTIVE="Never",
        GIT_EDITOR=":",
        GIT_SEQUENCE_EDITOR=":",
        GIT_MERGE_AUTOEDIT="no",
        GIT_SSH_COMMAND="ssh -o BatchMode=yes",
        SSH_ASKPASS_REQUIRE="never",
        GIT_OPTIONAL_LOCKS="0",
        LC_ALL="C",
    )
    # Stash and other porcelain commands generate their own magic pathspecs.
    # Override parsing only for invocations that take explicit file paths.
    if "--" in args and args[0] in {
        "add",
        "rm",
        "restore",
        "checkout",
        "ls-files",
        "diff",
        "show",
        "log",
    }:
        env["GIT_LITERAL_PATHSPECS"] = "1"
    return env


_GIT = ("git", "--no-pager", "-c", "color.ui=false")
_GIT += ("-c", "core.quotePath=false", "-c", "submodule.recurse=false")


def _launch(
    folder: Path, args: tuple[str, ...], policy: OutputPolicy
) -> subprocess.Popen:
    source = open(policy.source, "rb") if policy.source else None
    try:
        return subprocess.Popen(
            [*_GIT, *args],
            cwd=folder,
            env=_environment(args) | policy.places,
            stdin=source or subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            start_new_session=os.name != "nt",
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except FileNotFoundError as exc:
        raise GitError(
            "Git is unavailable. Install Git and check the project folder."
        ) from exc
    finally:
        if source:  # Git has a handle of its own
            source.close()


def _check_deadline(cancel: threading.Event, deadline: float) -> None:
    if cancel.is_set():
        raise GitError("Git operation cancelled.")
    if time.monotonic() >= deadline:
        raise GitError("Git operation timed out.")


def _read_output(
    process: subprocess.Popen,
    cancel: threading.Event,
    deadline: float,
    limit: int,
) -> Result:
    """Collect bounded output while draining both streams until Git exits."""
    out, err = bytearray(), bytearray()
    readers = []
    for stream, buf, size in (
        (process.stdout, out, limit),
        (process.stderr, err, 65536),
    ):
        reader = threading.Thread(
            target=_capture, args=(stream, buf, size), daemon=True
        )
        reader.start()
        readers.append(reader)
    while process.poll() is None or any(r.is_alive() for r in readers):
        _check_deadline(cancel, deadline)
        for reader in readers:
            reader.join(timeout=0.025)
        if not any(r.is_alive() for r in readers) and process.poll() is None:
            cancel.wait(0.01)
    warning = redact(err.decode("utf-8", "replace").strip())
    return Result(
        process.returncode, bytes(out[:limit]), warning, len(out) > limit
    )


@dataclass(frozen=True)
class Budget:
    """One cancellation signal and deadline shared by a Git operation."""

    cancel: threading.Event
    deadline: float


@dataclass(frozen=True)
class OutputPolicy:
    """Expected exit codes and the maximum output a caller can accept."""

    accepted: tuple[int, ...] = (0,)
    limit: int = OUTPUT_LIMIT
    allow_truncated: bool = False
    source: Path | None = None  # a file that Git reads as its input
    # GIT_DIR and the like, for work in a store that is not the folder's own.
    places: dict[str, str] = field(default_factory=dict)


def command(
    folder: Path,
    args: tuple[str, ...],
    budget: Budget,
    policy: OutputPolicy = OutputPolicy(),
) -> Result:
    """Run one Git command, raising GitError on policy or budget failure."""
    cancel, deadline = budget.cancel, budget.deadline
    _check_deadline(cancel, deadline)
    process = _launch(folder, args, policy)
    try:
        result = _read_output(process, cancel, deadline, policy.limit)
    except GitError:
        _stop(process)
        raise
    if result.code not in policy.accepted:
        reason = (
            result.warning
            or redact(result.text.strip())
            or f"Git exited with code {result.code}."
        )
        raise GitError(reason[:65536])
    if result.truncated and not policy.allow_truncated:
        raise GitError(
            "Git output exceeds the size limit. Choose fewer files or commits."
        )
    return result
