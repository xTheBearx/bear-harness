"""Browser regressions and optional local chat integrations. See README for
setup."""

import asyncio
import os
import socket
import subprocess
import sys
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QUrl
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication

from bear_harness.agent import Agent
from bear_harness.chat import Chat
from bear_harness.driver import BrowserError, Driver, script, unpack
from bear_harness.sites import Site

HTML = """
<main></main>
<form><textarea placeholder="Message"></textarea><button \
type="submit">Send</button></form>
<script>
const form=document.querySelector("form"), \
box=document.querySelector("textarea"),
      main=document.querySelector("main");
window.sent=null;
if(location.hash==="#collapse")\
box.oninput=()=>box.value=box.value.replace(/\\s+/g," ");
form.onsubmit=e=>{
  e.preventDefault();
  window.sent=box.value;
  box.value="";
  const user=document.createElement("p");
  user.textContent=window.sent;
  main.append(user);
  const answer=document.createElement("div");
  answer.className="assistant-message";
  answer.textContent="Complete answer";
  main.append(answer);
  if(location.hash==="#hidden"){
    const stale=answer.cloneNode();
    stale.hidden=true;
    stale.textContent="Old branch";
    main.append(stale);
  }
  if(location.hash==="#hidden_call"){
    const stale=document.createElement("pre");
    stale.hidden=true;
    stale.textContent='@@tool read_file\\n{"path":"stale.vhd"}\\n@@end';
    main.append(stale);
  }
  if(location.hash==="#pause"){
    answer.textContent="First part";
    setTimeout(()=>answer.textContent="Complete answer",4300);
  }
  if(location.hash.startsWith("#busy")){
    const stop=document.createElement("button");
    stop.textContent="Stop generating";
    form.append(stop);
  }
};
</script>
"""

# Optional integration cases. Both chat apps run on loopback with scripted
# replies.
GRADIO_APP = """
import gradio as gr

def answer(message, history):
    if history:
        return "Verified 2718" if "test_marker" in message and "2718" in \
message else "Missing"
    return 'Reading.\\n\\n```text\\n@@tool \
read_file\\n{"path":"a.vhd"}\\n@@end\\n```'

gr.ChatInterface(answer).launch(server_name="127.0.0.1", \
server_port=PORT_NUMBER, share=False)
"""
STREAMLIT_APP = """
import streamlit as st

messages = st.session_state.setdefault("messages", [])
if text := st.chat_input("Message"):
    reply = 'Reading.\\n\\n```text\\n@@tool \
read_file\\n{"path":"a.vhd"}\\n@@end\\n```'
    if messages:
        reply = "Verified 2718" if "test_marker" in text and "2718" in text \
else "Missing"
    messages.extend([("user", text), ("assistant", reply)])
for role, content in messages:
    st.chat_message(role).markdown(content)
"""


class Page(Driver):
    def __init__(self, view):
        self.view = view

    async def url(self):
        return self.view.url().toString()

    async def frames(self):
        return []

    async def evaluate(self, code):
        result = asyncio.get_running_loop().create_future()
        self.view.page().runJavaScript(
            code, lambda r: result.done() or result.set_result(r)
        )
        return await asyncio.wait_for(result, 10)

    async def call(self, frame, function, *args):
        return unpack(await self.evaluate(script(function, args)))


class UI:
    def press_send(self, wanted, name=""):
        pass

    def found(self):
        pass

    def hint(self, message):
        pass


@pytest.fixture(scope="module")
def qt():
    return QApplication.instance() or QApplication([])


async def pump(qt):
    while True:
        qt.processEvents()
        await asyncio.sleep(0.01)


@asynccontextmanager
async def browser(qt, width, height):
    view = QWebEngineView()
    view.resize(width, height)
    view.show()
    task = asyncio.create_task(pump(qt))
    try:
        yield view
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        view.close()
        view.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        qt.processEvents()


async def _load_chat(view, case):
    url = "http://127.0.0.1/#" + case
    ready = asyncio.get_running_loop().create_future()
    view.loadFinished.connect(lambda ok: ready.done() or ready.set_result(ok))
    view.setHtml(HTML, QUrl(url))
    assert await asyncio.wait_for(ready, 8)
    page = Page(view)
    selector = "" if case == "busy_learn" else ".assistant-message"
    timeout = 1 if case.startswith("busy") else 6
    site = Site(
        "fixture", url, submit="auto", reply=selector, reply_timeout=timeout
    )
    return Chat(site, page, UI())


async def _change_before_sending(chat, msg, monkeypatch):
    page = chat.driver
    press = chat._press_send

    async def reformat(expected):
        await page.evaluate(
            "box.value = box.value.trimStart().replaceAll('  ', ' ')"
        )
        await press(expected)

    monkeypatch.setattr(chat, "_press_send", reformat)
    with pytest.raises(BrowserError, match="changed before sending"):
        await asyncio.wait_for(chat.send(msg), 5)
    assert await page.evaluate("window.sent === null")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    [
        "control",
        "hidden",
        "hidden_call",
        "collapse",
        "late_change",
        "busy",
        "busy_learn",
        "pause",
    ],
)
async def test_interface(qt, case, monkeypatch):
    async with browser(qt, 850, 600) as view:
        chat = await _load_chat(view, case)
        page = chat.driver
        assert (await chat.survey())["input"] == "found"
        msg = "Check this VHDL.\n  q <= d; -- comment\n  x <= q;"
        if case == "late_change":
            await _change_before_sending(chat, msg, monkeypatch)
            return
        if case == "collapse":
            with pytest.raises(BrowserError, match="spacing or line breaks"):
                await asyncio.wait_for(chat.send(msg), 5)
            assert await page.evaluate("window.sent === null")
            return
        original = msg.replace("\n", "\r\n") if case == "control" else msg
        await asyncio.wait_for(chat.send(original), 5)
        assert await page.evaluate("window.sent") == msg
        if case.startswith("busy"):
            with pytest.raises(BrowserError, match="without progress"):
                await asyncio.wait_for(chat.wait_reply(), 5)
        else:
            reply = await asyncio.wait_for(chat.wait_reply(), 14)
            assert reply.text.strip() == "Complete answer"
            assert not reply.blocks and not reply.panel


async def test_reply_discovery_ignores_old_calls_and_input(qt):
    async with browser(qt, 850, 600) as view:
        chat = await _load_chat(view, "control")
        assert (await chat.survey())["input"] == "found"
        page = chat.driver
        await page.evaluate(
            r"""main.innerHTML = '<pre>@@tool stale\n{}\n@@end</pre>'"""
        )
        await chat.send("Read the current file")
        await page.evaluate(
            r"""main.lastElementChild.innerHTML =
                '<pre>@@tool current\n{}\n@@end</pre>'"""
        )
        learned = await page.call(
            "", "learn", chat._selectors, "Read the current file"
        )
        assert learned["calls"] == ["@@tool current\n{}\n@@end"]
        assert await page.evaluate(
            "typeof window.callContainer === 'undefined' && "
            "typeof window.bestSibling === 'undefined'"
        )


class Log(UI):
    def __init__(self):
        self.messages = []
        self.results = []

    def say(self, text):
        self.messages.append(text)

    def activity(self, title, result, ok=True):
        self.results.append((title, result, ok))


def _launch(tmp_path, framework, port):
    app = tmp_path / "local_chat.py"
    command = [sys.executable]
    if framework == "gradio":
        app.write_text(
            GRADIO_APP.replace("PORT_NUMBER", str(port)), encoding="utf-8"
        )
        command.append(str(app))
    else:
        app.write_text(STREAMLIT_APP, encoding="utf-8")
        command += [
            "-m",
            "streamlit",
            "run",
            str(app),
            "--server.address=127.0.0.1",
            f"--server.port={port}",
            "--server.headless=true",
            "--browser.gatherUsageStats=false",
        ]
    env = dict(
        os.environ,
        GRADIO_ANALYTICS_ENABLED="False",
        NO_PROXY="localhost,127.0.0.1",
    )
    return subprocess.Popen(command, cwd=tmp_path, env=env)


async def _wait_for_server(proc, framework, port):
    while True:
        assert proc.poll() is None, f"{framework} exited during startup"
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                break
        except OSError:
            await asyncio.sleep(0.2)


async def _turn(view, url, project, framework):
    view.load(QUrl(url))
    ui = Log()
    chat = Chat(Site("fixture", url, submit="auto"), Page(view), ui)
    while (await chat.survey())["input"] != "found":
        await asyncio.sleep(0.2)
    await asyncio.sleep(1)
    await chat.survey()
    agent = Agent(chat, SimpleNamespace(tools={}), project, ui)
    await agent.turn(
        "Read the VHDL file in this folder and report the integer."
    )
    print(framework, chat.site.reply, ui.messages)
    assert len(ui.results) == 1 and ui.results[0][2]
    assert "test_marker" in ui.results[0][1]
    assert "Verified 2718" in ui.messages[-1]


def _shutdown(proc):
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


@pytest.mark.skipif(
    os.getenv("BEAR_HARNESS_FRAMEWORKS") != "1",
    reason="optional local frameworks",
)
@pytest.mark.asyncio
@pytest.mark.parametrize("framework", ["gradio", "streamlit"])
async def test_framework_loop(qt, tmp_path, framework):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}/"
    project = tmp_path / "project"
    project.mkdir()
    (project / "a.vhd").write_text(
        "signal test_marker : integer := 2718;", encoding="utf-8"
    )
    async with browser(qt, 1100, 780) as view:
        proc = _launch(tmp_path, framework, port)
        try:
            async with asyncio.timeout(90):
                await _wait_for_server(proc, framework, port)
                await _turn(view, url, project, framework)
        finally:
            _shutdown(proc)
