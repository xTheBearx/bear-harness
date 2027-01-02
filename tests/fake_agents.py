"""Stand-ins for outside agents, as programs of their own.

Run as "claude" it is used like Claude Code in its mode for scripts, and run
as "acp" it speaks the Agent Client Protocol, the way the real ones do. What it
does comes from a file with a list of steps for each message.
"""

import json
import os
import re
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path

HOME = Path(os.environ.get("FAKE_AGENT", "."))
ASK, NO = "ask", "no"


def steps_for(text):
    """What to do about a message, which is kept for the test to read."""
    with (HOME / "heard.jsonl").open("a", encoding="utf-8") as heard:
        line = {"text": text, "folder": os.getcwd(), "args": sys.argv[2:]}
        heard.write(json.dumps(line) + "\n")
    path = HOME / "steps.json"
    turns = json.loads(path.read_text(encoding="utf-8"))
    turn = turns.pop(0) if turns else [["say", "Nothing to do."]]
    path.write_text(json.dumps(turns), encoding="utf-8")
    return turn


def edit(path, old, new):
    path = Path(path)
    data = path.read_bytes() if path.exists() else b""
    path.parent.mkdir(parents=True, exist_ok=True)
    old, new = old.encode(), new.encode()
    path.write_bytes(data.replace(old, new) if old else new)


def run(command):
    done = subprocess.run(  # bear: allow unsafe_call - fake Bash tool
        command, shell=True, capture_output=True, text=True
    )
    return done.returncode == 0, done.stdout + done.stderr


def sleep_with_a_child(name):
    """Something that runs on for long, in a process of its own."""
    code = "import time; time.sleep(60)"
    child = subprocess.Popen([sys.executable, "-c", code])
    (HOME / name).write_text(str(child.pid))
    child.wait()


def decision(text, what):
    """The answer of a lead to the request in a message."""
    code = re.search(r"the code ([0-9a-f]{8})", text)[1]
    head = json.dumps({"code": code, "decision": what})
    call = f"@@tool decide_request\n{head}\n@@reason\nIt is its task\n@@end"
    return f"~~~~\n{call}\n~~~~"


class Claude:
    """One run of it, with one message."""

    def __init__(self, args):
        self.args = args
        self.settings = self._file("--settings")
        servers = self._file("--mcp-config").get("mcpServers", {})
        self.server = next(iter(servers.values()), None)
        self.calls = 0
        known = self._after("--resume")
        self.session = known or self._after("--session-id")
        self.place = HOME / f"session-{self.session}"
        if known and not self.place.exists():
            text = f"No conversation found with session ID: {known}"
            print(text, file=sys.stderr)
            self.tell(type="result", is_error=True, total_cost_usd=0)
            sys.exit(1)
        self.place.touch()

    def _after(self, name):
        found = name in self.args
        return self.args[self.args.index(name) + 1] if found else ""

    def _file(self, name):
        path = self._after(name)
        return json.loads(Path(path).read_text()) if path else {}

    def tell(self, **message):
        print(json.dumps(message), flush=True)

    def allowed(self, tool, given, number):
        rules = self.settings.get("permissions", {}).get("ask", [])
        if tool not in rules:
            return ""
        arguments = {"tool_name": tool, "input": given, "tool_use_id": number}
        params = {"name": "decide", "arguments": arguments}
        body = {"jsonrpc": "2.0", "id": 7, "method": "tools/call"}
        secret = os.environ["BEAR_HARNESS_ASK"]
        head = self.server["headers"]["Authorization"]
        head = head.replace("${BEAR_HARNESS_ASK}", secret)
        request = urllib.request.Request(
            self.server["url"],
            json.dumps(body | {"params": params}).encode(),
            {"Authorization": head, "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request) as answer:
            result = json.loads(answer.read())["result"]
        verdict = json.loads(result["content"][0]["text"])
        return verdict.get("message", "")

    def use(self, tool, given, act, asks=True):
        self.calls += 1
        number = f"toolu_{self.calls}"
        part = {"type": "tool_use", "id": number, "name": tool}
        content = [part | {"input": given}]
        self.tell(type="assistant", message={"content": content})
        refusal = self.allowed(tool, given, number) if asks else ""
        ok, text = (False, refusal) if refusal else act()
        part = {"type": "tool_result", "tool_use_id": number}
        part |= {"content": text, "is_error": not ok}
        self.tell(type="user", message={"content": [part]})

    def work(self, text):
        key = os.environ.get("FAKE_PAYS", "ANTHROPIC_API_KEY")
        head = {"type": "system", "subtype": "init", "apiKeySource": key}
        self.tell(**head, session_id=self.session)
        cost, said = 0.0, ""
        for kind, *what in steps_for(text):
            if kind in ("say", "decide"):
                said = what[0] if kind == "say" else decision(text, what[0])
                part = {"type": "text", "text": said}
                self.tell(type="assistant", message={"content": [part]})
            elif kind == "cost":
                cost = what[0]
            else:
                getattr(self, f"_{kind}")(*what)
        end = {"is_error": False, "result": said, "total_cost_usd": cost}
        self.tell(type="result", session_id=self.session, **end)

    def _edit(self, path, old, new, asks=ASK):
        path = str(Path(path).absolute())
        given = {"file_path": path, "old_string": old, "new_string": new}
        given |= {"replace_all": False}
        if not old:
            given = {"file_path": path, "content": new}
        act = lambda: (True, edit(path, old, new) or "Done.")  # noqa: E731
        self.use("Edit" if old else "Write", given, act, asks == ASK)

    def _run(self, command, asks=ASK):
        given = {"command": command}
        self.use("Bash", given, lambda: run(command), asks == ASK)

    def _read(self, path):
        given = {"file_path": str(Path(path).absolute())}
        self.use("Read", given, lambda: (True, Path(path).read_text()))

    def _summarize(self):
        about = {"trigger": "auto", "pre_tokens": 150_000}
        head = {"type": "system", "subtype": "compact_boundary"}
        self.tell(**head, session_id=self.session, compact_metadata=about)

    def _web(self, url):
        self.use("WebFetch", {"url": url}, lambda: (True, "A page."))

    def _long(self, name):
        sleep_with_a_child(name)

    def _crash(self, text):
        print(text, file=sys.stderr)
        os._exit(3)

    def _problem(self, text):
        end = {"is_error": True, "result": text, "total_cost_usd": 0}
        self.tell(type="result", session_id=self.session, **end)
        sys.exit(1)


def claude(args):
    signed_in = not (HOME / "signed-out").exists()
    if args == ["--version"]:
        print("2.1.355 (Claude Code)")
    elif args == ["auth", "status"]:
        how = "claude.ai" if signed_in else "none"
        print(json.dumps({"loggedIn": signed_in, "authMethod": how}))
    elif not signed_in:
        part = {"type": "text", "text": "Not logged in"}
        error = {"error": "authentication_failed"}
        print(json.dumps({"type": "system", "subtype": "init"}))
        message = {"type": "assistant", "message": {"content": [part]}}
        print(json.dumps(message | error))
        sys.exit(1)
    else:
        one = Claude(args)
        one.work(sys.stdin.read())


class Acp:
    """It stays and answers one request after the other."""

    def __init__(self):
        self.calls, self.cost, self.mode = 0, 0.0, "agent"
        self.tells_summaries = False
        self.session = self.stopped = ""

    def tell(self, **message):
        print(json.dumps({"jsonrpc": "2.0"} | message), flush=True)

    def update(self, update_, **what):
        update = {"sessionUpdate": update_} | what
        params = {"sessionId": self.session, "update": update}
        self.tell(method="session/update", params=params)

    def serve(self):
        for line in sys.stdin:
            message = json.loads(line)
            method, params = message.get("method"), message.get("params")
            if "id" not in message:
                continue
            name = method.replace("/", "_")
            result = getattr(self, name, lambda _p: None)(params)
            if isinstance(result, int):
                error = {"code": result, "message": "It cannot be done"}
                self.tell(id=message["id"], error=error)
            else:
                self.tell(id=message["id"], result=result)

    def initialize(self, params):
        if (HOME / "silent").exists():
            (HOME / "began").write_text(str(os.getpid()))
            time.sleep(60)
        about = params["clientCapabilities"].get("session", {})
        self.tells_summaries = "compaction" in about
        version = 9 if (HOME / "other-version").exists() else 1
        can = {} if (HOME / "forgetful").exists() else {"resume": {}}
        return {
            "protocolVersion": version,
            "agentCapabilities": {"sessionCapabilities": can},
        }

    def _modes(self):
        modes = [{"id": one, "name": one} for one in ("read-only", "agent")]
        return {"currentModeId": self.mode, "availableModes": modes}

    def session_new(self, _params):
        if (HOME / "signed-out").exists():
            return -32000
        self.session = str(uuid.uuid4())
        (HOME / f"session-{self.session}").touch()
        return {"sessionId": self.session, "modes": self._modes()}

    def session_resume(self, params):
        if not (HOME / f"session-{params['sessionId']}").exists():
            return -32002
        self.session = params["sessionId"]
        return {"modes": self._modes()}

    def session_set_mode(self, params):
        self.mode = params["modeId"]
        (HOME / "mode").write_text(self.mode)
        return {}

    def session_prompt(self, params):
        self.stopped = ""
        text = params["prompt"][0]["text"]
        for kind, *what in steps_for(text):
            if kind in ("say", "decide"):
                said = what[0] if kind == "say" else decision(text, what[0])
                for part in (said[:4], said[4:]):
                    content = {"type": "text", "text": part}
                    self.update("agent_message_chunk", content=content)
            elif kind == "cost":
                cost = {"amount": what[0], "currency": "USD"}
                self.update("usage_update", used=1, size=9, cost=cost)
            else:
                getattr(self, f"_{kind}")(*what)
            if self.stopped:
                break
        return {"stopReason": self.stopped or "end_turn"}

    def _summarize(self):
        if self.tells_summaries:
            for state in ("in_progress", "completed"):
                about = {"compactionId": "cmp_1", "status": state}
                self.update("compaction_update", **about)

    def use(self, call, act, asks):
        """Codex stops its turn when something is declined."""
        self.calls += 1
        call = {"toolCallId": f"call{self.calls}", "status": "pending"} | call
        self.update("tool_call", **call)
        if asks == ASK and not self._may(call):
            self.stopped = "cancelled"
            return
        ok, text = act()
        content = [
            {"type": "content", "content": {"type": "text", "text": text}}
        ]
        state = "completed" if ok else "failed"
        number = {"toolCallId": call["toolCallId"]}
        self.update("tool_call_update", **number, status=state, content=content)

    def _may(self, call):
        kinds = ("allow_always", "allow_once", "reject_once")
        options = [{"optionId": k, "name": k, "kind": k} for k in kinds]
        if (HOME / "only-for-good").exists():
            del options[1]
        params = {"sessionId": self.session, "options": options}
        call = {k: v for k, v in call.items() if k != "content"}
        params |= {"toolCall": call}
        method = "session/request_permission"
        self.tell(id=900 + self.calls, method=method, params=params)
        while True:
            answer = json.loads(sys.stdin.readline())
            if answer.get("method") == "session/cancel":
                self.cancelled = True
                continue
            outcome = answer["result"]["outcome"]
            assert outcome.get("optionId") != "allow_always"
            return outcome.get("optionId") == "allow_once"

    def _edit(self, path, old, new, asks=ASK):
        path = str(Path(path).absolute())
        here = Path(path)
        text = here.read_bytes().decode() if here.exists() else None
        after = text.replace(old, new) if old else new
        diff = {"type": "diff", "path": path, "newText": after}
        call = {"kind": "edit", "title": "Edit files"}
        call |= {"locations": [{"path": path}]}
        call |= {"content": [diff | {"oldText": text}]}
        act = lambda: (True, edit(path, old, new) or "Done.")  # noqa: E731
        self.use(call, act, asks)

    def _run(self, command, asks=ASK):
        given = {"command": f"/bin/bash -lc '{command}'", "cwd": os.getcwd()}
        call = {"kind": "execute", "title": command, "rawInput": given}
        self.use(call, lambda: run(command), asks)

    def _read(self, path):
        full = str(Path(path).absolute())
        call = {"kind": "read", "title": "Read it"}
        call |= {"locations": [{"path": full}]}
        self.use(call, lambda: (True, Path(path).read_text()), NO)

    def _long(self, name):
        sleep_with_a_child(name)

    def _crash(self, text):
        print(text, file=sys.stderr)
        os._exit(3)


if __name__ == "__main__":
    if sys.argv[1] == "claude":
        claude(sys.argv[2:])
    else:
        Acp().serve()
