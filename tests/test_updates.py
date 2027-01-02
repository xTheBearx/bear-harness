"""What a look for a newer release comes to, against a stand-in."""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest

from bear_harness import updates
from bear_harness.updates import LATEST, RELEASES, look, parts


@pytest.fixture
def github(monkeypatch):
    monkeypatch.setattr(updates, "package_version", lambda: "0.9.0")

    class Answers(BaseHTTPRequestHandler):
        status, body, asked = 200, b"{}", 0

        def do_GET(self):
            Answers.asked += 1
            self.send_response(Answers.status)
            self.end_headers()
            self.wfile.write(Answers.body)

        def log_message(self, *_args):
            """Keep the output of the tests short."""

    server = HTTPServer(("127.0.0.1", 0), Answers)
    Thread(target=server.serve_forever, daemon=True).start()
    Answers.address = f"http://127.0.0.1:{server.server_port}"
    yield Answers
    server.shutdown()
    server.server_close()


def test_only_the_releases_of_this_program_over_https():
    path = "xTheBearx/bear-harness/releases"
    assert RELEASES == f"https://github.com/{path}"
    assert LATEST == f"https://api.github.com/repos/{path}/latest"
    assert parts("v1.10.0") > parts("1.9.3")


@pytest.mark.parametrize("git", [True, False])
def test_newer_same_and_none(github, monkeypatch, git):
    monkeypatch.setattr(updates, "_from_git", lambda: git)
    github.body = json.dumps({"tag_name": "v0.10.0"}).encode()
    found = look(github.address)
    assert found.newer and "v0.10.0 is there. You have v0.9.0" in found.text
    assert found.command == ("git pull" if git else "")
    assert ("download page" in found.text) != git
    github.body = json.dumps({"tag_name": "v0.9.0"}).encode()
    assert look(github.address).text == "You have the newest release, v0.9.0."
    github.status = 404
    found = look(github.address)
    assert found.text.startswith("No release has been published yet.")
    assert not found.newer and github.asked == 3


def test_what_cannot_be_read_is_said(github):
    for body, words in (
        (b"<html>", "not with a release"),
        (json.dumps({"tag_name": "nightly"}).encode(), "nightly"),
    ):
        github.body = body
        with pytest.raises(ValueError, match=words):
            look(github.address)
    with pytest.raises(ValueError, match="cannot be reached"):
        look("http://127.0.0.1:9")
