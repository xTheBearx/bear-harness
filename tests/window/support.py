"""Polling, site training and inspection for local chat tests."""

import json
import time

from PySide6.QtCore import QEventLoop
from PySide6.QtWidgets import QApplication

EDIT = """Changing it.
~~~~
@@tool read_file
{"path": "a.vhd"}
@@end
@@tool edit_file
{"path": "a.vhd"}
@@old
  q <= d;
@@new
  q <= "<b>" & d;
@@end
~~~~
"""


def spin(seconds=0.05):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)


def until(check, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if result := check():
            return result
        spin()
    raise AssertionError(f"timed out waiting for {check}")


def js(w, code):
    out = []
    # Qt returns numbers and text from a page, but not lists.
    w.browser.web.site_page.runJavaScript(
        f"JSON.stringify(eval({json.dumps(code)}))", 0, out.append
    )
    value = until(lambda: out)[0]
    return json.loads(value) if value else None


def log_text(w):
    from bear_harness.assistant import TextBlock

    return "\n".join(
        b.toPlainText() for b in w.assistant.findChildren(TextBlock)
    )


def teach(w, server):
    """Send one message by hand, as a user does on a new site, so the reply is
    found."""
    until(lambda: w.report.get("input") == "found")
    server.replies.append("Hello by hand.")
    js(w, "box.value = 'hi'; document.querySelector('[type=submit]').click()")
    until(lambda: w.report.get("reply") == "found")
    server.received.clear()


def names(w):
    return [w.tabs.tabText(i) for i in range(w.tabs.count())]


OLD = b"begin\r\n  q <= d;\r\nend;\r\n"
NEW = b"begin\r\n  q <= not d;\r\nend;\r\n"


def call(name, **args):
    return f"~~~~\n@@tool {name}\n{json.dumps(args)}\n@@end\n~~~~"


def edit(old="  q <= d;", new="  q <= not d;"):
    head = '@@tool edit_file\n{"path": "a.vhd"}'
    return f"~~~~\n{head}\n@@old\n{old}\n@@new\n{new}\n@@end\n~~~~"


def asked_of(api, number=-1):
    return api.asked[number]["messages"][-1]["content"]


def allow(w, page):
    w._allow(until(lambda: page.conversation.approval))


def idle(w):
    until(lambda: not w.agents_busy)
