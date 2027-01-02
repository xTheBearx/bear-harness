"""Takes the approval requests of Claude Code, as a small MCP server.

It listens on this computer only. Each run of the program gets a secret of its
own, and one without a secret is not heard. All that a caller can do here is
ask, so nothing is allowed by knowing it.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import threading
from collections.abc import Awaitable, Callable
from concurrent.futures import CancelledError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

NAME, TOOL = "bear-harness", "decide"
SECRET = "BEAR_HARNESS_ASK"  # the variable with the secret of a run
LONGEST = 32 * 1024 * 1024  # bytes of one request
GONE = "Nobody can decide this any more. Do not try it another way."

Wants = Callable[[str, dict, str], Awaitable[str | None]]

_TOOLS = [
    {
        "name": TOOL,
        "description": "Ask the user, or the lead of this agent.",
        "inputSchema": {"type": "object"},
    }
]


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args) -> None:
        """Nothing. What agents ask for is private."""

    def _reply(self, status: int, data: dict | None = None) -> None:
        body = json.dumps(data).encode() if data else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        self._reply(405)

    do_DELETE = do_GET

    def do_POST(self) -> None:
        given = self.headers.get("Authorization", "").removeprefix("Bearer ")
        wants = self.server.desk.find(given)
        size = int(self.headers.get("Content-Length") or 0)
        if not wants or not 0 < size <= LONGEST:
            self.close_connection = True
            self._reply(403)
            return
        try:
            message = json.loads(self.rfile.read(size))
        except ValueError:
            self._reply(400)
            return
        if "id" not in message:
            self._reply(202)
            return
        result = self.server.desk.answer(wants, message)
        answer = {"jsonrpc": "2.0", "id": message["id"]} | result
        try:
            self._reply(200, answer)
        except OSError:
            pass  # the agent was stopped meanwhile


class AskServer:
    """One for the program. It starts with the first agent that needs it."""

    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop
        self._open: dict[str, Wants] = {}
        self._server: ThreadingHTTPServer | None = None

    def entry(self) -> dict:
        """Where it is, in the words of an MCP settings file."""
        if not self._server:
            self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
            self._server.daemon_threads = True
            self._server.desk = self
            threading.Thread(
                target=self._server.serve_forever, name="asks", daemon=True
            ).start()
        return {
            "type": "http",
            "url": f"http://127.0.0.1:{self._server.server_port}/mcp",
            "headers": {"Authorization": f"Bearer ${{{SECRET}}}"},
        }

    def open(self, wants: Wants) -> str:
        """Take the requests of one run. Returns its secret."""
        secret = secrets.token_urlsafe(32)
        self._open[secret] = wants
        return secret

    def shut(self, secret: str) -> None:
        self._open.pop(secret, None)

    def find(self, given: str) -> Wants | None:
        for secret, wants in list(self._open.items()):
            if secrets.compare_digest(secret.encode(), given.encode()):
                return wants
        return None

    def answer(self, wants: Wants, message: dict) -> dict:
        """The result of one call, or what is wrong with it."""
        params = message.get("params") or {}
        method = message.get("method")
        if method == "initialize":
            return {
                "result": {
                    "protocolVersion": params.get("protocolVersion"),
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": NAME, "version": "1"},
                }
            }
        if method == "tools/list":
            return {"result": {"tools": _TOOLS}}
        if method == "tools/call" and params.get("name") == TOOL:
            text = json.dumps(self._decide(wants, params.get("arguments")))
            return {"result": {"content": [{"type": "text", "text": text}]}}
        return {"error": {"code": -32601, "message": "There is no such thing."}}

    def _decide(self, wants: Wants, given) -> dict:
        """Waits as long as the user takes."""
        given = given if isinstance(given, dict) else {}
        asked = given.get("input")
        asked = asked if isinstance(asked, dict) else {}
        tool = str(given.get("tool_name", ""))
        work = wants(tool, asked, str(given.get("tool_use_id", "")))
        try:
            waiting = asyncio.run_coroutine_threadsafe(work, self.loop)
            refusal = waiting.result()
        except (CancelledError, RuntimeError):
            work.close()
            refusal = GONE
        if refusal is None:
            return {"behavior": "allow", "updatedInput": asked}
        return {"behavior": "deny", "message": refusal}

    def close(self) -> None:
        self._open.clear()
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
