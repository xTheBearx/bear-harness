"""Shared offscreen Qt, temporary project and local chat fixtures."""

import os
import shutil
import ssl
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import keyring
import pytest
from fake_api import start_api
from keyring.backend import KeyringBackend

from bear_harness import api_service

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if hasattr(os, "geteuid") and os.geteuid() == 0:
    os.environ.setdefault(
        "QTWEBENGINE_DISABLE_SANDBOX", "1"
    )  # Chromium refuses root otherwise

# The test sites use a certificate made for the tests.
os.environ.setdefault(
    "QTWEBENGINE_CHROMIUM_FLAGS", "--ignore-certificate-errors"
)

PAGE = Path(__file__).with_name("chat.html").read_bytes()


class FakeUI:
    """Stands in for the backend: answers approvals from a list and records what
    was shown.
    An answer is None to allow, or the message for the AI."""

    def __init__(self, answers=()):
        self.answers = list(answers)
        self.log = []
        self.always = set()

    async def approve(self, ask):
        always_key = ask.always_key
        if always_key in self.always:
            return None
        self.log += [ask.title, ask.detail, *(str(c) for c in ask.change or ())]
        answer = self.answers.pop(0)
        if answer == "always":
            assert always_key
            self.always.add(always_key)
            return None
        return answer

    def say(self, text):
        self.log.append(text)

    error = hint = say

    def activity(self, text, result, ok=True):
        self.log.append(f"{text} {'ok' if ok else 'failed'}")

    def press_send(self, wanted, name=""):
        self.log.append(f"press_send={wanted}")

    @property
    def output(self):
        return "\n".join(self.log)


@pytest.fixture(autouse=True)
def harness_home(tmp_path, monkeypatch):
    monkeypatch.setenv("BEAR_HARNESS_HOME", str(tmp_path / "home"))


class MemoryStore(KeyringBackend):
    """A key store that is gone after the test."""

    priority = 5

    def __init__(self):
        self.keys = {}

    def get_password(self, service, username):
        return self.keys.get((service, username))

    def set_password(self, service, username, password):
        self.keys[service, username] = password

    def delete_password(self, service, username):
        del self.keys[service, username]


@pytest.fixture(autouse=True)
def key_store(monkeypatch):
    """No test may touch the keys of whoever runs it."""
    store, before = MemoryStore(), keyring.get_keyring()
    keyring.set_keyring(store)
    monkeypatch.setattr("bear_harness.api_keys._held", {})
    yield store
    keyring.set_keyring(before)


@pytest.fixture
def api(monkeypatch):
    """A stand-in for every provider, so that no real one is asked."""
    httpd = start_api()
    monkeypatch.setitem(api_service.ADDRESSES, "anthropic", httpd.url)
    yield httpd
    httpd.go_on.set()
    httpd.shutdown()


class ChatHandler(BaseHTTPRequestHandler):
    def _send(self, body, kind):
        self.send_response(200)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        port = self.server.server_port
        if self.path.startswith(("/framed", "/nested")):
            inner = "framed" if self.path.startswith("/nested") else ""
            host = "127.0.0.1" if inner else "localhost"
            src = f"http://{host}:{port}/{inner}"
            self._send(
                f'<iframe width=750 height=450 src="{src}">'.encode(),
                "text/html",
            )
        elif self.path.startswith("/slow"):
            self.server.go_on.wait(
                40
            )  # like a page waiting for a smart card's PIN
            self._send(PAGE, "text/html")
        elif self.path.startswith("/login"):
            self._send(
                b"<textarea></textarea><input type=password>", "text/html"
            )
        else:
            self._send(PAGE, "text/html")

    def do_POST(self):
        text = self.rfile.read(int(self.headers["Content-Length"])).decode()
        self.server.received.append(text)
        time.sleep(self.server.delay)
        reply = self.server.replies.pop(0)
        reply = reply(text) if callable(reply) else reply
        self._send(reply.encode(), "text/plain")

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    """A chat site whose replies come from server.replies; messages land in
    server.received."""

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), ChatHandler)
    httpd.received, httpd.replies, httpd.delay = [], [], 0
    httpd.go_on = threading.Event()
    httpd.url = f"http://127.0.0.1:{httpd.server_port}/"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.go_on.set()
    httpd.shutdown()


class Certificates:
    """Generate the short-lived server and badge fixtures in a test folder."""

    def __init__(self, folder):
        self.folder = folder

    def openssl(self, *args):
        subprocess.run(
            ["openssl", *args], cwd=self.folder, check=True, capture_output=True
        )

    def issue(self, name, subject, *lines):
        (self.folder / "ext").write_text("\n".join(lines))
        self.openssl(
            "req",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            f"{name}.key",
            "-out",
            "csr",
            "-subj",
            subject,
        )
        self.sign(name)

    def sign(self, name):
        self.openssl(
            "x509",
            "-req",
            "-in",
            "csr",
            "-CA",
            "ca.pem",
            "-CAkey",
            "ca.key",
            "-CAcreateserial",
            "-days",
            "30",
            "-extfile",
            "ext",
            "-out",
            f"{name}.pem",
        )

    def generate(self):
        self.openssl(
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            "ca.key",
            "-out",
            "ca.pem",
            "-subj",
            "/CN=Test CA",
        )
        self.issue("server", "/CN=localhost", "subjectAltName=DNS:localhost")
        self.issue("mail", "/CN=DOE.JANE", "extendedKeyUsage=emailProtection")
        self.issue(
            "card",
            "/CN=DOE.JANE",
            "extendedKeyUsage=clientAuth,1.3.6.1.4.1.311.20.2.2",
        )


class CardHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = (
            PAGE
            if self.connection.getpeercert()
            else b"<h1>No certificate</h1>"
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def card_site(tmp_path):
    """A site that signs people in by certificate, and the certificates of a
    work badge."""
    if not shutil.which("openssl"):
        pytest.skip("needs openssl")

    Certificates(tmp_path).generate()

    class Server(ThreadingHTTPServer):
        def finish_request(self, request, address):
            try:
                request = context.wrap_socket(request, server_side=True)
                super().finish_request(request, address)
                request.unwrap()
            except OSError:
                pass  # the browser hung up, to ask the user

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(tmp_path / "server.pem", tmp_path / "server.key")
    context.load_verify_locations(tmp_path / "ca.pem")
    context.verify_mode = ssl.CERT_OPTIONAL
    httpd = Server(("127.0.0.1", 0), CardHandler)
    httpd.url = f"https://localhost:{httpd.server_port}/"
    httpd.badge = [
        (tmp_path / f"{n}.pem", tmp_path / f"{n}.key") for n in ("mail", "card")
    ]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.shutdown()


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "a.py").write_bytes(b"x = 1\r\ny = 2\r\n")
    (root / ".env").write_text("TOKEN=abc\n")
    return root


@pytest.fixture
def hcomp(tmp_path):
    """A stand-in for hcomp. Its folder holds what it says."""
    folder = tmp_path / "hcomp folder"
    folder.mkdir()
    script = Path(__file__).with_name("fake_hcomp.py")
    if os.name == "nt":
        program = folder / "hcomp.cmd"
        program.write_text(f'@"{sys.executable}" "{script}" "%~dp0." %*\n')
    else:
        program = folder / "hcomp"
        program.write_text(
            f'#!/bin/sh\nexec "{sys.executable}" "{script}" "{folder}" "$@"\n'
        )
        program.chmod(0o755)
    return program
