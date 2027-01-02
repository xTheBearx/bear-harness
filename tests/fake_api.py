"""A stand-in for the providers of API agents. It speaks both formats, takes
any key but "wrong" and answers from a list."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODELS = [
    {"id": "claude-sonnet-5-6", "max_tokens": 128_000},
    {"id": "claude-haiku-4-5", "max_tokens": 8_000},
    {"id": "house-model"},
]
SIGNED = {"type": "thinking", "thinking": "", "signature": "signed"}


def anthropic_events(reply):
    """A streamed answer with a hidden thought, as the Messages API has it."""
    usage = {"input_tokens": 1000, "cache_read_input_tokens": 2000}
    usage |= {"cache_creation_input_tokens": 400, "output_tokens": 1}
    yield {"type": "message_start", "message": {"usage": usage}}
    start = {"type": "content_block_start", "index": 0}
    yield start | {"content_block": SIGNED | {"signature": ""}}
    yield _delta(0, "signature", "signed")
    yield {"type": "content_block_stop", "index": 0}
    yield {"type": "ping"}
    start = {"type": "content_block_start", "index": 1}
    yield start | {"content_block": {"type": "text", "text": ""}}
    for part in (reply[:7], reply[7:]):
        yield _delta(1, "text", part)
    yield {"type": "content_block_stop", "index": 1}
    yield {
        "type": "message_delta",
        "delta": {"stop_reason": "end_turn"},
        "usage": {"output_tokens": 500},
    }
    yield {"type": "message_stop"}


def _delta(index, kind, text):
    delta = {"type": f"{kind}_delta", kind: text}
    return {"type": "content_block_delta", "index": index, "delta": delta}


def openai_events(reply):
    for part in (reply[:7], reply[7:]):
        choice = {"index": 0, "delta": {"content": part}}
        yield {"choices": [choice | {"finish_reason": None}], "usage": None}
    yield {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
    yield {
        "choices": [],
        "usage": {"prompt_tokens": 3000, "completion_tokens": 500},
    }


class ApiHandler(BaseHTTPRequestHandler):
    def _answer(self, status, data, **headers):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(body)

    def _key(self):
        bearer = self.headers.get("Authorization", "").removeprefix("Bearer ")
        return self.headers.get("x-api-key") or bearer

    def _refused(self):
        self.server.keys.append(self._key())
        if self._key() == "wrong":
            self._answer(401, {"error": {"message": "bad key: wrong"}})
            return True
        if self.server.problems:
            status, text, headers = self.server.problems.pop(0)
            self._answer(status, {"error": {"message": text}}, **headers)
            return True
        return False

    def do_GET(self):
        if self._refused():
            return
        self._answer(200, {"data": self.server.models})

    def do_POST(self):
        length = int(self.headers["Content-Length"])
        body = json.loads(self.rfile.read(length))
        if self._refused():
            return
        self.server.asked.append(body)
        reply = self.server.replies.pop(0)
        if callable(reply):
            reply = reply(body["messages"][-1]["content"])
        if isinstance(reply, str):
            old = self.path.endswith("/messages")
            reply = (anthropic_events if old else openai_events)(reply)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        try:
            self._stream(reply)
        except OSError:
            self.server.hung_up.set()  # the harness stopped listening

    def _stream(self, events):
        for event in events:
            if event == "wait":
                self.server.waiting.set()
                self.server.go_on.wait(20)
                continue
            self.wfile.write(f"data: {json.dumps(event)}\n\n".encode())
            self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")

    def log_message(self, *args):
        pass


def start_api():
    """The server. ``asked`` holds the requests, ``keys`` all keys it saw."""
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), ApiHandler)
    httpd.asked, httpd.keys, httpd.replies = [], [], []
    httpd.problems, httpd.models = [], MODELS
    httpd.waiting, httpd.go_on = threading.Event(), threading.Event()
    httpd.hung_up = threading.Event()
    httpd.url = f"http://127.0.0.1:{httpd.server_port}"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd
