"""Project-scoped MCP server for named Git operations."""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import threading
from pathlib import Path
from urllib.parse import urlsplit

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from . import git_mcp_tools as tools
from .git_api import GitError, Repository, redact

_CONFIRM = "Confirm this operation with the user, then pass confirm=true."


def _validate_address(url, parsed):
    if (
        "[redacted]" in url
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or (parsed.scheme == "https" and parsed.username is not None)
    ):
        raise ToolError(
            "Remove credentials and URL parameters. "
            "Use Git's credential helper."
        )


def _remote_url(url: str) -> None:
    """MCP must not turn a remote into a second local filesystem endpoint."""
    try:
        parsed = urlsplit(url)
        _validate_address(url, parsed)
        if (
            parsed.scheme in ("https", "ssh")
            and parsed.hostname
            and parsed.path
        ):
            return
        if re.fullmatch(r"[\w.-]+@[\w.-]+:[^\s?#]+", url):
            return
    except ValueError:
        pass  # it is no address, which is refused as well
    raise ToolError("Use a credential-free HTTPS or SSH remote URL.")


class _Session:
    def __init__(self, project: Path):
        self.project = project.resolve(strict=True)
        if not self.project.is_dir():
            raise NotADirectoryError(self.project)
        self._identity = self.project.stat()
        self._lock = threading.Lock()

    async def run(self, action: str, **args) -> dict:
        if args.pop("confirm", True) is not True:
            raise ToolError(_CONFIRM)
        # Each request has a cancellation target. Hold the lock until Git
        # stops and releases the index, even if the client cancels.
        repo = Repository(self.project, root_only=True)
        cancelled = threading.Event()
        try:
            return await asyncio.to_thread(
                self._execute, repo, cancelled, action, args
            )
        except asyncio.CancelledError:
            cancelled.set()
            repo.cancel()
            raise
        except GitError as error:
            raise ToolError(redact(str(error))) from None
        except OSError:
            raise ToolError(
                "Cannot access the selected project. Check the folder and Git."
            ) from None

    def _execute(
        self,
        repo: Repository,
        cancelled: threading.Event,
        action: str,
        args: dict,
    ):
        def call(name, /, **options):
            if cancelled.is_set():
                raise GitError("Cancelled.")
            return repo.run(name, **options)

        with self._lock:
            if not os.path.samestat(self._identity, self.project.stat()):
                raise ToolError(
                    "The selected folder has changed. Restart the server."
                )
            if "url" in args:
                _remote_url(args["url"])
            if action in ("fetch", "pull", "push"):
                _check_destination(call, action, args)
            return call(action, **args)


def _check_destination(call, action, args):
    destination = args.pop("destination")
    _remote_url(destination)
    remotes = call("remotes")["remotes"]
    remote = next((r for r in remotes if r["name"] == args["remote"]), None)
    key = "push_url" if action == "push" else "url"
    if not remote or remote[key + "s"] != [destination]:
        raise ToolError(
            f"Specify one configured remote and its exact "
            f"{key} from git_remotes."
        )


def create_server(project: Path, *, allow_write: bool = False) -> MCPServer:
    """Build a fresh server for one project with a fixed set of tools."""
    run = _Session(project).run
    server = MCPServer(
        "bear-harness",
        title="Bear Harness Git",
        instructions=(
            "Use git_status first. File paths are literal and "
            "relative to the repository root. "
            "After any change or conflict, check git_status again. "
            + (
                "Ask the user before sending confirm=true. "
                "Check destinations with git_remotes."
                if allow_write
                else (
                    "Read-only. Writes require starting the server "
                    "with --allow-write."
                )
            )
        ),
        log_level="WARNING",
    )
    _register(server, run, allow_write)
    return server


def _register(server, run, allow_write):
    def annotations(*, read=False, destructive=False, network=False):
        return server.tool(
            structured_output=True,
            annotations=ToolAnnotations(
                readOnlyHint=read,
                destructiveHint=destructive,
                openWorldHint=network,
            ),
        )

    tools.register_reads(run, annotations(read=True))
    if allow_write:
        write = annotations()
        risky = annotations(destructive=True)
        network = annotations(destructive=True, network=True)
        tools.register_changes(run, write, risky)
        tools.register_refs(run, write, risky)
        tools.register_stashes(run, write, risky)
        tools.register_operations(run, risky)
        tools.register_remotes(run, risky, network)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Serve Bear Harness Git tools over local MCP stdio."
    )
    parser.add_argument(
        "project",
        type=Path,
        nargs="?",
        default=Path.cwd(),
        help="Repository root",
    )
    parser.add_argument(
        "--allow-write",
        action="store_true",
        help="Also expose tools that change Git or files",
    )
    options = parser.parse_args()
    try:
        server = create_server(options.project, allow_write=options.allow_write)
    except OSError:
        parser.error("Select an existing project directory.")
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
