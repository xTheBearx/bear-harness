"""What an outside agent asks for, and who may decide it."""

import asyncio
import json
import threading
import urllib.error
import urllib.request
from unittest.mock import AsyncMock, Mock

import pytest

from bear_harness.ask_server import SECRET, AskServer
from bear_harness.outside_acp import AcpTalk
from bear_harness.outside_acp import act_of as acp_act
from bear_harness.outside_claude import act_of as claude_act
from bear_harness.outside_judge import describe, judge, whole_change
from bear_harness.outside_process import OutsideError
from bear_harness.outside_service import KINDS, OutsideSetup
from bear_harness.outside_talk import Diff
from bear_harness.sites import SiteError
from bear_harness.tools import ProjectTools


@pytest.fixture
def files(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "a.vhd").write_bytes(b"one\r\ntwo\r\n")
    return ProjectTools(root, None)


def kind(files, tool, **given):
    ask = judge(claude_act("1", tool, given), files)
    return ask and ask.kind


def test_kinds_of_edits(files):
    def edit(path, new="x"):
        return kind(files, "Write", file_path=str(path), content=new)

    assert edit(files.root / "a.vhd") == "edit"
    assert edit("a.vhd") == "edit"
    assert edit(files.root / ".env") == "secret"
    assert edit(files.root / ".git" / "config") == "user"
    assert edit(files.root / ".git" / "hooks" / "pre-commit") == "user"
    assert edit(files.root.parent / "b.txt") == "outside"
    assert edit("../b.txt") == "outside"
    assert edit("") == "user"
    # A notebook is changed in a way that nobody here can show.
    assert kind(files, "NotebookEdit", notebook_path="a.ipynb") == "user"


def test_a_link_out_of_the_folder_is_outside(files):
    try:
        (files.root / "away").symlink_to(files.root.parent)
    except OSError:
        pytest.skip("This computer allows no links")
    given = {"file_path": "away/b.txt", "content": "x"}
    assert kind(files, "Write", **given) == "outside"
    assert kind(files, "Read", file_path="away/b.txt") == "outside"


def test_kinds_of_the_rest(files):
    assert kind(files, "Read", file_path="a.vhd") is None
    assert kind(files, "Grep", pattern="x") is None
    assert kind(files, "Read", file_path="/etc/hosts") == "outside"
    assert kind(files, "Read", file_path="~/.ssh/id_rsa".strip("~/")) in (
        "secret",
        None,
    )
    assert kind(files, "Bash", command="git push") not in (None, "command")
    assert kind(files, "Bash", command="") == "user"
    assert kind(files, "WebFetch", url="https://example.com") == "outside"
    assert kind(files, "SomethingNew", a=1) == "user"
    assert kind(files, "Write", file_path="a\0b", content="x") == "user"


def test_the_change_is_shown_only_if_it_is_clear(files):
    path = files.root / "a.vhd"
    before = "one\r\ntwo\r\n"
    good = [Diff("a.vhd", "one\ntwo", "one\n2")]
    assert whole_change(path, good) == (before, "one\r\n2\r\n")
    path.write_text("x x")
    assert whole_change(path, [Diff("a.vhd", "x", "y")]) is None
    every = [Diff("a.vhd", "x", "y", True)]
    assert whole_change(path, every) == ("x x", "y y")
    path.write_bytes(b"\xff\xfe")
    assert whole_change(path, [Diff("a.vhd", None, "y")]) is None


def test_commands_as_the_protocol_tells_them(files):
    call = {"toolCallId": "1", "kind": "execute", "title": "Run it"}
    told = call | {"rawInput": {"command": ["/bin/bash", "-lc", "ls -l"]}}
    assert describe(acp_act(told), files) == "Run ls -l"
    assert judge(acp_act(call), files).kind == "user"  # no command to see
    helper = claude_act("3", "Agent", {"prompt": "x"})
    assert describe(helper, files) == "Start a helper of its own"
    assert judge(helper, files) is None
    new = claude_act("4", "SomethingNew", {"a": 1})
    assert describe(new, files) == "Use SomethingNew"
    strange = {"toolCallId": "2", "kind": "edit", "title": "Edit"}
    assert judge(acp_act(strange), files).kind == "user"


def test_setup():
    setup = OutsideSetup("other", "opencode acp", session="s", folder="/p")
    assert setup.title == "opencode" and setup.parts() == ["opencode", "acp"]
    assert setup.fresh().session == ""
    assert OutsideSetup("claude").command == KINDS["claude"].program
    with pytest.raises(SiteError):
        OutsideSetup("other", "  ")
    with pytest.raises(SiteError, match="No closing quotation"):
        OutsideSetup("other", '"my agent acp')
    with pytest.raises(ValueError):
        OutsideSetup("unknown", "x")
    other = OutsideSetup("other", "another acp")
    other.go_on_from(setup)
    assert other.session == ""


async def test_one_that_cannot_be_asked_to_stop_is_ended():
    talk = AcpTalk(Mock(setup=OutsideSetup("codex", session="s")))
    run = talk.run = Mock(running=True)
    run.write = AsyncMock(side_effect=OutsideError("It no longer listens."))
    run.close = AsyncMock()
    await talk.stop()
    run.close.assert_awaited_once()
    assert talk.run is None


@pytest.fixture
def asks():
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever)
    thread.start()
    server = AskServer(loop)
    yield server
    server.close()
    loop.call_soon_threadsafe(loop.stop)
    thread.join()
    loop.close()


def put(server, secret, **message):
    entry = server.entry()
    head = entry["headers"]["Authorization"]
    head = head.replace(f"${{{SECRET}}}", secret)
    body = json.dumps({"jsonrpc": "2.0", "id": 1} | message).encode()
    request = urllib.request.Request(
        entry["url"], body, {"Authorization": head}
    )
    with urllib.request.urlopen(request, timeout=10) as answer:
        return json.loads(answer.read())


def verdict(server, secret, tool="Edit"):
    given = {"tool_name": tool, "input": {"a": 1}, "tool_use_id": "t"}
    params = {"name": "decide", "arguments": given}
    told = put(server, secret, method="tools/call", params=params)
    return json.loads(told["result"]["content"][0]["text"])


def test_each_run_has_a_secret_of_its_own(asks):
    async def wants(tool, given, _number):
        assert given == {"a": 1}
        return None if tool == "Edit" else "Not that"

    secret = asks.open(wants)
    assert verdict(asks, secret) == {
        "behavior": "allow",
        "updatedInput": {"a": 1},
    }
    told = verdict(asks, secret, "Bash")
    assert told == {"behavior": "deny", "message": "Not that"}
    with pytest.raises(urllib.error.HTTPError) as e:
        verdict(asks, "wrong")
    assert e.value.code == 403
    asks.shut(secret)
    with pytest.raises(urllib.error.HTTPError):
        verdict(asks, secret)


def test_nothing_is_allowed_if_something_breaks(asks):
    async def wants(*_args):
        raise RuntimeError("It broke")

    assert verdict(asks, asks.open(wants))["behavior"] == "deny"
