"""The whole way through a copy, with real files, real Git and commands that
run: news of the project, files that Git ignores and what commands reach."""

import os
import subprocess

import pytest

from bear_harness.copy_ignored import IgnoredWindow

from .support import asked_of, call, edit, idle, until
from .test_api_agents import add, ask
from .test_side_by_side import words


def git(root, *args):
    done = subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True
    )
    return done.stdout


@pytest.fixture
def builder(make, api, project):
    """An agent with a copy of a repository, in which it changed a line."""
    (project / "a.vhd").write_bytes(b"begin\n  q <= d;\nend;\n")
    (project / "note.txt").write_bytes(b"one\n")
    (project / ".gitignore").write_bytes(b"tools/\n")
    git(project, "init", "-q", "-b", "main")
    git(project, "config", "user.email", "me@example.invalid")
    git(project, "config", "user.name", "Me")
    git(project, "add", ".")
    git(project, "commit", "-qm", "one")
    w = make()
    page = add(w, "builder")
    w.set_own_copy(page.agent, True)
    allowed(w, api, "Invert q", edit())
    until(lambda: w.copy_news(page.agent))
    return w, w.copies[page.agent.copy_id].folder


def allowed(w, api, text, wanted):
    """Send a request, and allow the one thing that the agent asks for."""
    api.replies += [wanted, "Done."]
    until(lambda: w.assistant.send_button.isEnabled())
    w.send(text)
    approval = until(lambda: w._chat.conversation.approval)
    w._allow(approval)
    idle(w)
    return approval


def run(w, api, command):
    """Let the agent run a command. Returns the request, and what came out."""
    approval = allowed(w, api, "Go on", call("run_command", command=command))
    return approval, asked_of(api)


def opened(w):
    w.show_copies(w._chat.agent)
    until(lambda: not w.copy_window.busy)
    return w.copy_window


def test_news_and_a_clash(builder, api, project):
    """A commit and a new file come by themselves, the same line does not."""
    w, copy = builder
    (project / "note.txt").write_bytes(b"two\n")
    git(project, "commit", "-qam", "two")
    (project / "a.vhd").write_bytes(b"begin\n  q <= e;\nend;\n")
    (project / "new.vhd").write_bytes(b"new\n")
    api.replies.append("Seen.")
    ask(w, "Go on")
    assert "now in your copy too: new.vhd, note.txt" in asked_of(api)
    assert (copy / "note.txt").read_bytes() == b"two\n"
    assert (copy / "new.vhd").exists()
    assert b"not d" in (copy / "a.vhd").read_bytes()
    assert "you decide when you bring it in: a.vhd" in words(w._chat)
    window = opened(w)
    assert window.table.rows[0].cells()[2] == "⚠ Decide"
    assert not window.bring.isEnabled()
    window.view.settle.buttons["theirs"].click()
    window.view.settle.buttons["manual"].click()
    window.bring.click()
    until(lambda: window.can_undo and not window.busy)
    assert b"q <= not d;" in (project / "a.vhd").read_bytes()
    assert git(project, "status", "--short") == " M a.vhd\n?? new.vhd\n"


def test_a_command_needs_an_ignored_file(builder, api, project):
    w, copy = builder
    (project / "tools").mkdir()
    (project / "tools" / "words.txt").write_text("from the tool\n")
    command = "git hash-object tools/words.txt > hash.txt"
    _, out = run(w, api, command)
    assert "Exit code 0" not in out and "words.txt" in out
    window = opened(w)
    window.ignored.click()
    dialog = until(lambda: window.findChild(IgnoredWindow))
    dialog.checks["tools/"].click()
    dialog.use.click()
    until(lambda: (copy / "tools" / "words.txt").exists())
    until(lambda: not window.busy)
    _, out = run(w, api, command)
    assert "Exit code 0" in out
    assert len((copy / "hash.txt").read_text().strip()) == 40
    assert not (project / "hash.txt").exists()


def test_what_a_command_reaches(builder, api, project):
    """It starts in the copy. What the user allows can still go further, and
    what a script does is not seen before."""
    w, copy = builder
    approval, _ = run(w, api, "git rev-parse --show-toplevel > made.txt")
    assert approval.title == "Run this command in the copy of builder?"
    assert not (project / "made.txt").exists()
    top = (copy / "made.txt").read_text().strip()
    assert copy.samefile(top)
    approval, _ = run(w, api, f'echo out > "{project / "out.txt"}"')
    assert approval.kind == "outside"  # no lead can allow this
    assert (project / "out.txt").exists()
    script = copy / ("reach.bat" if os.name == "nt" else "reach.sh")
    script.write_text(f'echo out > "{project / "reached.txt"}"\n')
    start = script.name if os.name == "nt" else f"sh {script.name}"
    approval, _ = run(w, api, start)
    assert approval.kind == "command"
    assert (project / "reached.txt").exists()
