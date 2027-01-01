"""Closing a window must let Qt dispose its pages without waiting on the
backend."""

import asyncio
import threading
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from bear_harness.backend import Backend
from bear_harness.driver import Driver
from bear_harness.mcp_client import McpTools
from bear_harness.sites import load_site
from bear_harness.webview import EmbeddedDriver


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


class SlowDriver(Driver):
    def __init__(self):
        self.watching = threading.Event()
        self.closing = threading.Event()
        self.release = threading.Event()
        self.closed = 0

    async def url(self):
        self.watching.set()
        await asyncio.Future()

    async def close(self):
        self.closing.set()
        if await asyncio.to_thread(self.release.wait, 4):
            self.closed += 1


@pytest.mark.parametrize("already_closing", [False, True])
def test_close_returns_before_driver_cleanup_and_only_closes_once(
    app, already_closing
):
    backend = Backend()
    driver = SlowDriver()
    try:
        backend.set_site(load_site("duck"), driver)
        assert driver.watching.wait(3)
        if already_closing:
            backend.forget(driver)
            assert driver.closing.wait(3)
        backend.close()
        backend.close()
        assert driver.closing.wait(3)
        assert not backend.wait_closed(timeout=0)
    finally:
        driver.release.set()
        backend.close()
        assert backend.wait_closed(timeout=3)
    assert driver.closed == 1 and backend.loop.is_closed()
    # Late notifications can still arrive while the window is being destroyed.
    backend.stop()
    backend.detect_again()
    backend.forget(driver)
    backend.close()


def test_one_slow_profile_cannot_hold_up_the_others(app):
    backend = Backend()
    first, second = SlowDriver(), SlowDriver()
    try:
        for driver in (first, second):
            backend.set_site(load_site("duck"), driver)
            assert driver.watching.wait(3)
        backend.close()
        assert first.closing.wait(3) and second.closing.wait(3)
    finally:
        first.release.set()
        second.release.set()
        backend.close()
        assert backend.wait_closed(timeout=3)
    assert first.closed == second.closed == 1


def test_dispose_with_embedded_page_request_pending_does_not_pump_qt(app):
    waiting = threading.Event()
    touched = []

    class Page:
        def url(self):
            touched.append("page")

    class DriverWithRequest(EmbeddedDriver):
        async def url(self):
            waiting.set()
            return await super().url()

    tab = SimpleNamespace(site_page=Page())
    driver = DriverWithRequest(tab)
    backend = Backend()
    try:
        backend.set_site(load_site("duck"), driver)
        assert waiting.wait(3)
        QTimer.singleShot(0, lambda: touched.append("timer"))
        backend.close()
        assert not touched
        tab.site_page = (
            None  # WebTab.drop_page does this before deleting the page
        )
    finally:
        backend.close()
        assert backend.wait_closed(timeout=3)
    app.processEvents()
    assert touched == ["timer"]


def test_shutdown_cancels_stalled_server_setup(app, tmp_path, monkeypatch):
    started, cancelled = threading.Event(), threading.Event()

    async def stuck(self):
        started.set()
        try:
            await asyncio.Future()
        finally:
            cancelled.set()

    monkeypatch.setattr(McpTools, "__aenter__", stuck)
    backend = Backend()
    try:
        backend.set_project(tmp_path)
        assert started.wait(3)
    finally:
        backend.close()
        assert backend.wait_closed(timeout=3)
    assert cancelled.is_set() and not backend.changing.locked()
