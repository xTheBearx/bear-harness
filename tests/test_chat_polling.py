"""Regressions for chat polling, continuations and per-frame page state."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication
from test_bear_interfaces import Page, pump

from bear_harness import chat as chat_module
from bear_harness import chat_controls
from bear_harness.chat import Chat, Reply
from bear_harness.driver import BrowserError, Driver, PageBusy
from bear_harness.sites import Site


@pytest.fixture
def chat(monkeypatch):
    """Advance only the chat's clock, without changing the event loop."""
    now = 0.0

    async def advance(delay):
        nonlocal now
        now += delay

    monkeypatch.setattr(chat_module, "asyncio", SimpleNamespace(sleep=advance))
    clock = SimpleNamespace(monotonic=lambda: now)
    monkeypatch.setattr(chat_module, "time", clock)
    site = Site(
        "poll",
        "http://localhost",
        reply=".answer",
        submit="auto",
        stable_seconds=0.1,
        reply_timeout=1.0,
        min_delay=0,
    )
    chat = Chat(site, AsyncMock(spec=Driver), Mock())
    chat._waiting = True
    return chat


def state(text, count=1, **changes):
    return {
        "text": text,
        "count": count,
        "blocked": False,
        "busy": False,
        "writing": False,
        "empty": False,
        **changes,
    }


@pytest.mark.parametrize("submit", ["auto", "manual"])
async def test_ask_once_then_join_continuation(chat, submit):
    chat.site.submit = submit
    head = state("Start", more="Continue generating")
    tail = state("Finish", count=2)
    chat._state = AsyncMock(side_effect=[head] * 4 + [tail] * 2)
    chat._read = AsyncMock(
        side_effect=[
            {"text": "Start", "blocks": ["a"]},
            {"text": "Finish", "blocks": ["b"]},
        ]
    )
    chat._missed = AsyncMock(return_value=None)
    chat.driver.call.return_value = True
    assert await chat.wait_reply() == Reply("Start\nFinish", ["a", "b"])
    assert not chat._waiting and not chat._told
    if submit == "auto":
        chat.driver.call.assert_awaited_once_with(
            "", "pressMore", chat._selectors, chat.site.hosts
        )
    else:
        chat.driver.show.assert_awaited_once()
        chat.ui.press_send.assert_any_call(True, "Continue generating")
    chat.ui.press_send.assert_called_with(False)


async def test_side_panel_restarts_timer_and_supplies_tool_blocks(chat):
    tool = "@@tool read_file\n{}\n@@end"
    first = state("Here", beside=1)
    last = state("Here", beside=len(tool))
    chat._state = AsyncMock(side_effect=[first, last, last])
    chat._read = AsyncMock(
        return_value={
            "text": "Here",
            "blocks": [],
            "panel": tool,
        }
    )
    assert await chat.wait_reply() == Reply("Here", [tool])
    assert chat._state.await_count == 3
    chat.driver.call.assert_not_awaited()


@pytest.mark.parametrize("text", ["Here", ""])
async def test_a_call_is_not_lost_while_the_page_moves(chat, text):
    """Looking for calls elsewhere fails once, just as the answer is ready."""
    chat._message = "Read a file"
    chat._state = AsyncMock(side_effect=[state(text, empty=not text)] * 9)
    chat._read = AsyncMock(return_value={"text": text, "blocks": []})
    tool = "@@tool read_file\n{}\n@@end"
    found = {"text": "", "calls": [tool], "selector": ".different"}
    chat.driver.call.side_effect = [PageBusy(), found]
    assert await chat.wait_reply() == Reply(tool, [tool])


async def test_later_answers_are_seen_if_the_page_moved_at_the_end(chat):
    chat.driver.call.side_effect = [PageBusy(), PageBusy(), "Done"]
    chat._state = AsyncMock(return_value=None)
    await chat.rest()
    assert await chat.later() is None and chat._resting is None
    assert await chat.later() is None and chat._resting == "Done"


@pytest.mark.parametrize("busy", [3, 99])
async def test_a_picked_reply_is_checked_once_the_page_is_there(
    chat, monkeypatch, busy
):
    """The place must not hold the user's own message."""
    monkeypatch.setattr(chat_controls.asyncio, "sleep", AsyncMock())
    chat._message = "Please read the whole file"
    mine = {"text": chat._message}
    chat.driver.call.side_effect = [PageBusy()] * busy + [mine]
    why = "your own message" if busy == 3 else "still loading"
    with pytest.raises(BrowserError, match=why):
        await chat._check_reply("", ".picked")


async def test_empty_answer_retries_navigation_and_recovers_a_call(chat):
    chat._message = "Read a file"
    chat._state = AsyncMock(side_effect=[state("", empty=True)] * 6)
    chat._read = AsyncMock(side_effect=[PageBusy(), {"text": "", "blocks": []}])
    tool = "@@tool read_file\n{}\n@@end"
    chat.driver.call.return_value = {
        "text": "",
        "calls": [tool],
        "selector": ".different",
    }
    assert await chat.wait_reply() == Reply(tool, [tool])
    assert chat.site.reply == ".different"
    assert chat._read.await_count == 2
    assert not chat._waiting


async def test_own_message_retries_selector_just_once(chat):
    chat.site.stable_seconds = 0.01  # Echoes wait ten stability periods.
    chat._message = "A sufficiently long message to identify its echo."
    chat._state = AsyncMock(side_effect=[state(chat._message)] * 4)
    chat._read = AsyncMock(return_value={"text": chat._message, "blocks": []})
    chat._find_place = AsyncMock(return_value=True)
    with pytest.raises(BrowserError, match="holds your own message"):
        await chat.wait_reply()
    chat._find_place.assert_awaited_once()
    chat.ui.press_send.assert_called_with(False)


async def test_idle_automatic_send_times_out_without_a_reply(chat):
    chat._state = AsyncMock(side_effect=[state("", count=0)] * 6)
    with pytest.raises(BrowserError, match="No reply arrived"):
        await chat.wait_reply()
    chat.ui.press_send.assert_called_with(False)


@pytest.fixture
async def reply_page():
    app = QApplication.instance() or QApplication([])
    view = QWebEngineView()
    task = asyncio.create_task(pump(app))
    try:
        ready = asyncio.get_running_loop().create_future()
        view.loadFinished.connect(
            lambda ok: ready.done() or ready.set_result(ok)
        )
        view.setHtml("""
        <div class="answer">
          <h2 id="heading-chat">Assistant said</h2>
          <p>Copy the text below</p>
          <button>Copy</button>
        </div>
        <button>Continue generating</button>
        <div role="status">Generating response</div>
        """)
        assert await asyncio.wait_for(ready, 8)
        yield Page(view)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        view.close()
        view.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


async def test_driver_reuses_page_state_and_keeps_helpers_private(reply_page):
    selectors = {"reply": ".answer"}
    first = await reply_page.call("", "state", selectors)
    assert first["text"].strip() == "Copy the text below"
    assert first["more"] == "Continue generating"
    assert first["writing"]
    await reply_page.evaluate("window.firstAPI = window.__wh; true")
    await reply_page.call("", "ignoreSigns")
    again = await reply_page.call("", "state", selectors)
    assert not again["writing"]
    assert await reply_page.evaluate(
        "window.firstAPI === window.__wh && "
        "!('said' in window) && !('buttonRows' in window)"
    )
