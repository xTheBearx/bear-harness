"""Run the shared chat scripts in a separate Edge or Chrome window.

The built-in browser in webview.py uses the same script and result format.
The separate browser uses its own profile for native sign-in, smart cards,
security keys and Windows Hello.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
from importlib.resources import files
from pathlib import Path
from urllib.parse import quote, urlsplit

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import async_playwright

from .design import overlay_style
from .record import log
from .sites import Site, home

APPROVAL_TIME = (
    180_000  # milliseconds the user has to approve the extension's connection
)

# The scripts share one private scope per frame. Preserve that frame's
# state across calls without exposing helper names to the page.
_PAGE_FILES = (
    "page_editors.js",
    "page_selectors.js",
    "page_answers.js",
    "page_input.js",
    "page.js",
)
LIBRARY = "\n".join(
    [
        "if (window.__wh == null) {",
        *(
            files("bear_harness").joinpath(name).read_text(encoding="utf-8")
            for name in _PAGE_FILES
        ),
        "}",
    ]
).replace("/*BEAR_STYLE*/ {}", json.dumps(overlay_style()))


class BrowserError(Exception):
    """A problem the user has to deal with."""


class PartMissing(BrowserError):
    """A part of the page was not found, so the user has to pick it."""

    def __init__(self, part: str, text: str) -> None:
        super().__init__(text)
        self.part = part  # of chat_controls.LABELS


class TabClosed(BrowserError):
    """The tab was closed in this window, so there is nothing to report."""


class PageBusy(Exception):
    """The page is loading or moving; try again in a moment."""


def script(call: str, args: tuple) -> str:
    """Build a single frame script that calls one page API and returns JSON."""
    # "<" is escaped only out of caution; json.dumps output is otherwise valid
    # JavaScript.
    arguments = ", ".join(json.dumps(a).replace("<", "\\u003c") for a in args)
    return (
        "(() => { try {\n"
        + LIBRARY
        + f"\nreturn JSON.stringify({{ok: window.__wh.{call}"
        f"({arguments})}}); }} catch (e) {{ return JSON.stringify({{error: "
        f"String(e)}}); }} }})()"
    )


def unpack(raw: object) -> object:
    if not isinstance(raw, str):
        raise PageBusy
    data = json.loads(raw)
    if "error" in data:
        raise BrowserError(f"The page could not be used: {data['error']}")
    return data.get("ok")


class Driver:
    """What Chat needs from a browser. A frame is named by its host; "" is the
    page itself."""

    async def start(self) -> None:
        pass

    async def url(self) -> str:
        raise NotImplementedError

    async def frames(self) -> list[str]:
        raise NotImplementedError

    async def call(self, frame: str, function: str, *args) -> object:
        raise NotImplementedError

    async def show(self) -> None:
        pass

    async def close(self) -> None:
        pass


def _browser_paths() -> dict[str, list[Path]]:
    if sys.platform == "win32":
        roots = [
            os.environ[v]
            for v in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData")
            if v in os.environ
        ]
        paths = {
            "edge": [
                Path(r, "Microsoft/Edge/Application/msedge.exe") for r in roots
            ],
            "chrome": [
                Path(r, "Google/Chrome/Application/chrome.exe") for r in roots
            ],
        }
    elif sys.platform == "darwin":
        apps = Path("/Applications")
        paths = {
            "edge": [apps / "Microsoft Edge.app/Contents/MacOS/Microsoft Edge"],
            "chrome": [apps / "Google Chrome.app/Contents/MacOS/Google Chrome"],
        }
    else:
        return _browser_commands()
    return paths


def _browser_commands() -> dict[str, list[Path]]:
    names = {
        "edge": ["microsoft-edge", "microsoft-edge-stable"],
        "chrome": [
            "google-chrome",
            "google-chrome-stable",
            "chromium",
            "chromium-browser",
        ],
    }
    return {
        k: [Path(p) for n in v if (p := shutil.which(n))]
        for k, v in names.items()
    }


def find_browser(choice: str) -> str:
    choice = os.environ.get("BEAR_HARNESS_BROWSER") or choice
    if choice not in ("auto", "edge", "chrome"):
        if Path(choice).is_file():
            return choice
        raise BrowserError(f"Browser not found: {choice}")
    paths = _browser_paths()
    # Edge first: on Windows it passes the Windows work account on without
    # extra setup.
    for kind in ("edge", "chrome") if choice == "auto" else (choice,):
        for path in paths[kind]:
            if path.is_file():
                return str(path)
    raise BrowserError(
        "Edge or Chrome was not found. Set BEAR_HARNESS_BROWSER to its path."
    )


def refuse_if_blocked(browser: str) -> None:
    """Say so at once if the company has turned off what the separate window
    needs."""
    if sys.platform != "win32":
        return
    import winreg

    edge = "edge" in Path(browser).name.casefold()
    key = "SOFTWARE\\Policies\\" + (
        "Microsoft\\Edge" if edge else "Google\\Chrome"
    )
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(root, key) as policies:
                allowed = winreg.QueryValueEx(
                    policies, "RemoteDebuggingAllowed"
                )[0]
        except OSError:
            continue  # nobody has set this policy
        if not allowed:
            raise BrowserError(
                "Your organisation has turned off remote debugging, which "
                "the separate window "
                f"needs. {OTHER_WAYS}"
            )


OTHER_WAYS = (
    'On the browser tab, set "Open in" to My everyday Edge (needs an '
    "extension) or Copy and paste."
)


class WindowDriver(Driver):
    """A separate Edge or Chrome window."""

    def __init__(self, site: Site) -> None:
        self.site = site
        self._playwright = self._browser = self._process = None
        self._loading: set[asyncio.Task] = set()
        self._tab = None  # the tab opened last

    def _command(self, browser: str, profile: Path) -> list[str]:
        servers = self.site.auth_servers
        return [
            browser,
            f"--user-data-dir={profile.resolve()}",
            # Port 0 lets the browser pick a free port, reachable only from
            # this computer.
            "--remote-debugging-port=0",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-mode",
            # Keep replies coming while the window is behind this one.
            "--disable-backgrounding-occluded-windows",
            "--disable-renderer-backgrounding",
            "--disable-background-timer-throttling",
            *([f"--auth-server-allowlist={servers}"] if servers else []),
            *self.site.browser_args,
            # Start on a blank page. A smart card or PIN prompt during
            # startup can stop the browser from accepting a connection.
            "about:blank",
        ]

    async def start(self) -> None:
        browser = find_browser(self.site.browser)
        refuse_if_blocked(browser)
        profile = home() / "profiles" / self.site.name
        profile.mkdir(parents=True, exist_ok=True, mode=0o700)
        port_file = profile / "DevToolsActivePort"
        port_file.unlink(missing_ok=True)
        command = self._command(browser, profile)
        nothing = subprocess.DEVNULL
        self._process = subprocess.Popen(
            command, stdin=nothing, stdout=nothing, stderr=nothing
        )
        await self._connect(lambda: self._endpoint(port_file))
        pages = self._browser.contexts[0].pages
        self._open(
            pages[0] if pages else await self._browser.contexts[0].new_page()
        )

    async def _connect(self, endpoint, **options) -> None:
        try:
            address = await endpoint()
            self._playwright = await async_playwright().start()
            self._browser = await self._playwright.chromium.connect_over_cdp(
                address, **options
            )
        except PlaywrightError as e:
            await self.close()
            raise BrowserError(
                f"Could not connect to the browser: {e.message}"
            ) from e
        except BaseException:
            await self.close()
            raise

    def _open(self, page) -> None:
        """Load the site without waiting for it: signing in can take the user
        minutes."""

        async def load() -> None:
            try:
                await page.goto(self.site.url, timeout=0)
            except PlaywrightError:
                pass  # the browser shows what went wrong

        self._tab = page
        page.on("console", lambda m: log.website(f"{m.type}: {m.text}"))
        task = asyncio.create_task(load())
        self._loading.add(task)
        task.add_done_callback(self._loading.discard)

    async def _endpoint(self, port_file: Path) -> str:
        for _ in range(300):
            if port_file.exists():
                lines = port_file.read_text().split()
                if len(lines) == 2:
                    return f"ws://127.0.0.1:{lines[0]}{lines[1]}"
            if self._process.poll() is not None:
                raise BrowserError(
                    "The browser closed straight away. If a window from "
                    "an earlier run is "
                    "still open for this site, close it and try again."
                )
            await asyncio.sleep(0.1)
        raise BrowserError(
            f"The browser did not allow a connection. A work policy may "
            f"block it. {OTHER_WAYS}"
        )

    def _closed(self) -> bool:
        return (
            self._process.poll() is not None or not self._browser.is_connected()
        )

    def _page(self):
        if self._closed():
            raise BrowserError(
                "The browser window was closed. Press Reopen on the "
                "browser tab."
            )
        pages = self._browser.contexts[0].pages
        # Never go back to an earlier chat's tab while a new one is still
        # loading or signing in.
        if self._tab in pages:
            pages = pages[pages.index(self._tab) :]
        # Sign-in can leave extra tabs, so prefer one on the chat's own host.
        for page in reversed(pages):
            if urlsplit(page.url).hostname in self.site.hosts:
                return page
        if not pages:
            raise BrowserError("The browser tab was closed.")
        return pages[-1]

    async def url(self) -> str:
        return self._page().url

    async def frames(self) -> list[str]:
        page = self._page()
        hosts = (
            urlsplit(f.url).hostname
            for f in page.frames
            if f != page.main_frame
        )
        return [h for h in hosts if h]

    async def call(self, frame: str, function: str, *args) -> object:
        page = self._page()
        where = page.main_frame
        if frame:
            where = next(
                (f for f in page.frames if urlsplit(f.url).hostname == frame),
                None,
            )
            if where is None:
                raise PageBusy
        try:
            raw = await asyncio.wait_for(
                where.evaluate(script(function, args)), 10
            )
        except (PlaywrightError, TimeoutError):
            raise PageBusy from None
        return unpack(raw)

    async def new_tab(self) -> None:
        """Open the site in a new tab, which then becomes the one in use."""
        self._page()  # raises if the window is gone
        try:
            page = await self._browser.contexts[0].new_page()
        except PlaywrightError as e:
            raise BrowserError(
                f"Could not open a tab: {e.message.splitlines()[0]}"
            ) from e
        self._open(page)

    async def show(self) -> None:
        try:
            await self._page().bring_to_front()
        except PlaywrightError:
            pass  # it is closing, and the next look at it says so

    async def close(self) -> None:
        if self._browser:
            try:
                session = await self._browser.new_browser_cdp_session()
                await session.send(
                    "Browser.close"
                )  # a clean exit saves the sign-in
            except PlaywrightError:
                pass  # it is closing already
        elif self._process:
            self._process.terminate()
        if self._process:
            try:
                await asyncio.to_thread(self._process.wait, 10)
            except subprocess.TimeoutExpired:
                self._process.kill()
        if self._playwright:
            await self._playwright.stop()
        self._browser = self._playwright = None


EXTENSION = (
    "mmlmfjhmonkocbjadbfplnigmagldckm"  # Microsoft's Playwright Extension
)
STORE = (
    f"https://chromewebstore.google.com/detail/playwright-extension/{EXTENSION}"
)


def find_extension(kind: str) -> str:
    """The browser profile ("Default", "Profile 1"...) that has the extension,
    or ""."""
    maker = {"edge": "Microsoft/Edge", "chrome": "Google/Chrome"}[kind]
    if sys.platform == "win32":
        data = Path(os.environ.get("LocalAppData", ""), maker, "User Data")
    elif sys.platform == "darwin":
        name = {"edge": "Microsoft Edge", "chrome": maker}[kind]
        data = Path.home() / "Library/Application Support" / name
    else:
        name = {"edge": "microsoft-edge", "chrome": "google-chrome"}[kind]
        data = Path.home() / ".config" / name
    found = [p.parent.parent for p in data.glob(f"*/Extensions/{EXTENSION}")]
    # With several, take the profile used last: a browser rewrites this file
    # all the time.
    used = [
        (p / "Preferences").stat().st_mtime
        for p in found
        if (p / "Preferences").exists()
    ]
    if len(used) == len(found) > 1:
        found = [found[used.index(max(used))]]
    return found[0].name if found else ""


class ExtensionDriver(WindowDriver):
    """The user's own running Edge or Chrome, with the sign-ins it already has.

    The Playwright Extension there asks the user to approve the connection. It
    warns that this
    exposes the whole browser; only the website's own tab is used here.
    """

    async def start(self) -> None:
        browser = find_browser(self.site.browser)
        kind = "edge" if "edge" in Path(browser).name.casefold() else "chrome"
        if self.site.browser in ("auto", "edge", "chrome"):
            profile = find_extension(kind)
            if not profile:
                raise BrowserError(
                    f"The Playwright Extension is not installed in "
                    f"{kind.capitalize()}. Install it "
                    f"from {STORE} and press Reopen. If your organisation "
                    f"blocks it, ask IT to "
                    'allow it, or set "Open in" to Copy and paste.'
                )
            channel = {"edge": "msedge", "chrome": "chrome"}[kind]
            address = f"extension://{channel}/{quote(profile)}"
        else:
            address = (
                f"extension://chromium?executablePath={quote(browser, safe='')}"
            )

        async def endpoint() -> str:
            return address

        names = ("client-name", "tab-group-title")
        headers = {f"x-playwright-extension-{n}": "Bear Harness" for n in names}
        await self._connect(endpoint, headers=headers, timeout=APPROVAL_TIME)
        pages = self._browser.contexts[0].pages
        if not any(urlsplit(p.url).hostname in self.site.hosts for p in pages):
            blank = next((p for p in pages if p.url == "about:blank"), None)
            self._open(blank or await self._browser.contexts[0].new_page())

    def _closed(self) -> bool:
        return not self._browser.is_connected()

    async def close(self) -> None:
        if self._browser:
            try:
                await self._browser.close()  # only ends the connection
            except PlaywrightError:
                pass  # the browser ended it first
        if self._playwright:
            await self._playwright.stop()
        self._browser = self._playwright = None
