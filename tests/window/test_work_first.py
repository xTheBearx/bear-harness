"""A helper is asked only once the work that it is asked about is done."""

import json
import sys

import pytest

from bear_harness.message_card import reason

from .support import spin, until
from .test_agent_mail import start, tell
from .test_api_agents import add
from .test_leads_window import deciding

ASK = tell("helper", "Review notes.md")
WAITS = "I wait for helper."


def call(name, raw="", **args):
    return f"~~~~\n@@tool {name}\n{json.dumps(args)}{raw}\n@@end\n~~~~"


WRITE = call("write_file", "\n@@content\nIt works.", path="notes.md")


@pytest.fixture
def duo(make, server, api, project):
    """A website agent in front and an API agent named helper. ``seen`` says
    what the helper found each time it was asked."""
    w = make()
    site, seen = w._chat, []
    add(w, "helper")
    w.use_page(site)

    def look(_text):
        file = project / "notes.md"
        seen.append(file.read_text() if file.exists() else None)
        return "It is fine."

    api.replies.append(look)
    return w, site, seen


def allow(w, site, reason=None):
    approval = until(lambda: site.conversation.approval)
    if reason is None:
        w.assistant.allow.emit(approval)
    else:
        w.assistant.decline.emit(approval, reason)
    until(lambda: site.conversation.approval is not approval)


def rest(w):
    until(lambda: not w.agents_busy)
    until(lambda: not any(m.state == "waits" for m in w.mail.values()))
    until(lambda: not w.agents_busy)


@pytest.mark.parametrize(
    "replies",
    [
        [ASK + "\n" + WRITE, WAITS],  # asked first, in one reply
        [ASK, WRITE, WAITS],  # asked first, in a reply of its own
        [WRITE + "\n" + ASK, WAITS],
        [WRITE, ASK, WAITS],
    ],
)
def test_helper_finds_the_file(duo, server, replies):
    w, site, seen = duo
    server.replies += [*replies, "Thanks."]
    start(w, "Create notes.md and have helper review it")
    until(lambda: site.conversation.approval)
    spin(2.5)  # the helper is free all the time
    assert seen == []
    allow(w, site)
    until(lambda: seen)
    assert seen == ["It works.\n"]
    rest(w)


ORDERS = [[ASK + "\n" + WRITE], [ASK, WRITE], [WRITE + "\n" + ASK]]


@pytest.mark.parametrize("replies", ORDERS)
def test_declined_file_is_not_reviewed(duo, server, api, replies):
    w, site, seen = duo
    server.replies += [*replies, "I did not get to write it."]
    start(w, "Create notes.md and have helper review it")
    allow(w, site, "not now")
    rest(w)
    spin(1.5)
    assert seen == [] and len(api.replies) == 1
    told = server.received[-1]
    assert "ot sent" in told and "write_file did not work" in told
    assert all(m.state == "withdrawn" for m in w.mail.values())


def test_asked_again_after_a_failure(duo, server):
    """The edit does not fit, so the AI does it in another way and writes
    again."""
    w, site, seen = duo
    edit = call("edit_file", "\n@@old\nx\n@@new\ny", path="notes.md")
    server.replies += [edit + "\n" + ASK, WRITE + "\n" + ASK, WAITS, "Thanks."]
    start(w, "Create notes.md and have helper review it")
    allow(w, site)
    until(lambda: seen)
    rest(w)
    assert seen == ["It works.\n"] and len(w.mail) == 2


@pytest.mark.parametrize("code, asked", [(0, 1), (3, 0)])
def test_command_has_to_be_over_and_right(duo, server, code, asked):
    w, site, seen = duo
    project = w.project
    python = "import time; time.sleep(2.5); open('notes.md', 'w').write('Made')"
    (project / "make.py").write_text(f"{python}; raise SystemExit({code})")
    run = call("run_command", command=f"{sys.executable} make.py")
    server.replies += [ASK + "\n" + run, WAITS, "Thanks."]
    start(w, "Make notes.md and have helper review it")
    allow(w, site)
    spin(1.5)
    assert seen == []  # it still runs
    rest(w)
    spin(1.5)
    assert seen == ["Made"] * asked


def test_stop_holds_back_what_was_written(duo, server):
    w, site, seen = duo
    server.replies += [ASK, WRITE]
    start(w, "Create notes.md and have helper review it")
    until(lambda: site.conversation.approval)
    w.stop()
    until(lambda: not w.agents_busy)
    spin(1.5)
    (message,) = w.mail.values()
    assert seen == [] and (message.state, message.why) == ("held", "cut")
    assert "before its work was done" in reason(message)


def test_lead_is_still_asked_during_the_turn(duo, server, api, project):
    """A request for an approval cannot wait, as the turn waits for it."""
    w, _site, seen = duo
    w.set_lead("fake", "helper")
    api.replies.insert(0, deciding())
    api.replies.insert(1, "I allowed it.")
    server.replies += [ASK + "\n" + WRITE, WAITS, "Thanks."]
    start(w, "Create notes.md and have helper review it")
    until(lambda: seen)
    rest(w)
    assert seen == ["It works.\n"] and w.decisions[0].decider == "helper"
