"""The browser inside the window, and the prompts it needs for signing in."""

from __future__ import annotations

import asyncio
import threading

from PySide6.QtCore import QDateTime, QEvent, QObject, Qt, QUrl, Signal
from PySide6.QtWebEngineCore import (
    QWebEngineLoadingInfo,
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineScript,
    QWebEngineWebAuthUxRequest,
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QDialog,
    QMessageBox,
    QVBoxLayout,
)
from shiboken6 import delete

from .driver import Driver, PageBusy, TabClosed, script, unpack
from .frames import Notice, Prompt, dress
from .record import log
from .sites import home
from .ui import clean

WORLD = (
    QWebEngineScript.ScriptWorldId.ApplicationWorld.value
)  # apart from the page's own scripts

# What a certificate may be used for, as object ids in their stored form.
LIMITED = bytes.fromhex("0603551d25")  # only for the uses it lists
SIGN_IN = (
    bytes.fromhex("06082b06010505070302"),
    bytes.fromhex("0604551d2500"),
)  # sites, anything
SMART_CARD = bytes.fromhex("060a2b060104018237140202")  # signing in to Windows


def _certificate_choice(c, now):
    """Sort by sign-in support, validity and smart card preference."""
    data = bytes(c.toDer().data())
    card, expired = SMART_CARD in data, c.expiryDate() < now
    usable = card or LIMITED not in data or any(use in data for use in SIGN_IN)
    text = (
        f"{c.subjectDisplayName()}"
        f"{' (smart card sign-in)' if card else ''}, "
        f"issued by {c.issuerDisplayName()}, "
        f"{'EXPIRED' if expired else 'valid until'} "
        f"{c.expiryDate().toString('yyyy-MM-dd')}"
    )
    return not usable, expired, not card, text, c


def sign_in_choices(certificates: list) -> list[tuple[str, object]]:
    """The certificates that can sign someone in, best first, each with a line
    describing it.

    Work badges also hold certificates for signing and encrypting e-mail, under
    the same name.
    """
    now = QDateTime.currentDateTime()
    choices = [_certificate_choice(c, now) for c in certificates]
    if any(not c[0] for c in choices):
        choices = [c for c in choices if not c[0]]
    choices.sort(key=lambda c: c[:3])
    return [(f"{i}. {c[3]}", c[4]) for i, c in enumerate(choices, 1)]


class Page(QWebEnginePage):
    """A page that can ask for client certificates, security keys and new
    windows."""

    def __init__(
        self, profile: QWebEngineProfile, view: QWebEngineView
    ) -> None:
        super().__init__(profile, view)
        self.view = view
        self.selectClientCertificate.connect(self._certificate)
        self.webAuthUxRequested.connect(self._security_key)
        self.loadingChanged.connect(self._loading)
        self.renderProcessTerminated.connect(
            lambda how, code: log.note(
                "load", f"the page's process ended: {how.name}, {code}"
            )
        )

    def javaScriptConsoleMessage(
        self, level, message: str, line: int, source: str
    ) -> None:
        # Only to the debug log. Qt would print it in the terminal as well.
        log.website(f"{level.name.removesuffix('MessageLevel')}: {message}")

    def _loading(self, info) -> None:
        if info.status() != QWebEngineLoadingInfo.LoadStatus.LoadStartedStatus:
            name = (
                info.status()
                .name.removeprefix("Load")
                .removesuffix("Status")
                .lower()
            )
            code = f", {info.errorCode()} {info.errorString()}".rstrip()
            log.note(
                "load", f"{info.url().host() or 'an empty page'}: {name}{code}"
            )

    def createWindow(self, _kind) -> QWebEnginePage:
        """Sign-in pages often open a second window; show it as a dialog."""
        popup = Popup(self)
        popup.show()
        return popup.page

    def _certificate(self, selection) -> None:
        choices = dict(sign_in_choices(selection.certificates()))
        text = (
            f"{selection.host().host()} asks for your smart card or "
            f"certificate.\n"
            "Windows may then ask for your PIN, in a window that can open "
            "behind this one.\n\n"
            "If you cancel, press Retry card on the browser tab to be "
            "asked again."
        )
        name = Prompt(
            self.view, "Sign in with a certificate", text, "Use this one"
        ).choice(list(choices))
        log.note(
            "sign-in",
            f"{len(choices)} certificates offered, "
            f"{'one' if name else 'none'} chosen",
        )
        if name:
            selection.select(choices[name])
        else:
            selection.selectNone()

    def _security_key(self, request: QWebEngineWebAuthUxRequest) -> None:
        self._key_box: QMessageBox | None = None
        request.stateChanged.connect(
            lambda state: self._key_step(request, state)
        )
        self._key_step(request, request.state())

    def _key_step(self, request: QWebEngineWebAuthUxRequest, state) -> None:
        states = QWebEngineWebAuthUxRequest.WebAuthUxState
        site = request.relyingPartyId()
        if self._key_box:
            box, self._key_box = self._key_box, None
            box.done(0)
        if state == states.SelectAccount:
            ask = Prompt(
                self.view, "Sign in", f"Account for {site}:", "Sign in"
            )
            name = ask.choice(request.userNames())
            request.setSelectedAccount(name) if name else request.cancel()
        elif state == states.CollectPin:
            self._prompt_pin(request, site)
        elif state in (states.FinishTokenCollection, states.RequestFailed):
            self._prompt_key(request, site, state == states.RequestFailed)

    def _prompt_pin(self, request, site: str) -> None:
        reasons = QWebEngineWebAuthUxRequest.PinEntryReason
        info = request.pinRequest()
        prompt = {
            reasons.Set: "Choose a PIN for your security key",
            reasons.Change: "Choose a new PIN for your security key",
        }.get(info.reason, "Enter your security key's PIN")
        if info.error != QWebEngineWebAuthUxRequest.PinEntryError.NoError:
            prompt += (
                f"\nThat PIN was not accepted. Attempts left: "
                f"{info.remainingAttempts}"
            )
        pin = Prompt(self.view, site, prompt + ":", "Use this PIN").text(
            hidden=True
        )
        request.cancel() if pin is None else request.setPin(pin)

    def _prompt_key(self, request, site: str, failed: bool) -> None:
        text = (
            "The security key could not be used. Try again, or set "
            '"Open in" to Separate '
            "Edge window."
            if failed
            else f"Touch your security key to sign in to {site}."
        )
        buttons = QMessageBox.StandardButton
        self._key_box = box = Notice(self.view, "Security key", text)
        box.setStandardButtons(
            buttons.Retry | buttons.Cancel if failed else buttons.Cancel
        )

        def done(result: int) -> None:
            if result == buttons.Retry:
                request.retry()
            elif result == buttons.Cancel:
                request.cancel()

        box.finished.connect(done)
        box.open()


class Popup(QDialog):
    """A page that a website opened. It has to be gone before the profile."""

    def __init__(self, opener: Page) -> None:
        super().__init__(
            opener.view.window(),
            Qt.WindowType.FramelessWindowHint,
            objectName="popup",
        )
        self.setSizeGripEnabled(True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(720, 720)
        view = QWebEngineView(self)
        self.page = Page(opener.profile(), view)
        view.setPage(self.page)
        self.page.titleChanged.connect(self._name)
        self.page.urlChanged.connect(self._name)
        self.page.windowCloseRequested.connect(self.close)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(view)
        dress(self)

    def _name(self, _news) -> None:
        """Whose page it is comes first, as it has the frame of the program."""
        host = self.page.url().host() or "An empty page"
        words = f"{host}: {self.page.title()}".rstrip(": ")
        self.setWindowTitle(clean(words))


SEARCH = Qt.KeyboardModifier.ControlModifier | Qt.Key.Key_K


class WebTab(QWebEngineView):
    """One tab of the built-in browser, holding one chat."""

    conversation = None  # what the Assistant shows for this chat
    agent = None  # who works in this chat

    def __init__(
        self, site_name: str, profile: QWebEngineProfile, url: str
    ) -> None:
        super().__init__()
        self.site_name = site_name
        self.site_page: Page | None = None
        self.driver = EmbeddedDriver(self)
        self.open(profile, url)

    def childEvent(self, event) -> None:
        super().childEvent(event)
        if event.type() == QEvent.Type.ChildPolished:
            event.child().installEventFilter(self)  # it gets the keys

    def eventFilter(self, _part, event) -> bool:
        """On Linux, a text box of a page would take Ctrl+K for itself."""
        if event.type() == QEvent.Type.ShortcutOverride:
            return event.keyCombination() == SEARCH
        return False

    def open(self, profile: QWebEngineProfile, url: str) -> None:
        self.site_page = Page(profile, self)
        self.setPage(self.site_page)
        self.site_page.load(QUrl(url))

    def drop_page(self) -> None:
        page, self.site_page = self.site_page, None
        if page:
            delete(page)

    def dispose(self) -> None:
        self.drop_page()
        self.deleteLater()


class Profiles:
    """Each website keeps its sign-in in its own profile, shared by its tabs."""

    def __init__(self) -> None:
        self._open: dict[str, QWebEngineProfile] = {}

    def get(self, name: str) -> QWebEngineProfile:
        if name not in self._open:
            folder = home() / "web" / name
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            profile = QWebEngineProfile(name)
            profile.setPersistentStoragePath(str(folder))
            profile.setCachePath(str(folder / "cache"))
            self._open[name] = profile
        return self._open[name]

    def renew(self, name: str) -> QWebEngineProfile:
        """Start the site's profile afresh, once all its pages are gone.

        The browser remembers which certificate was chosen, and also that none
        was: without
        this, someone who cancelled or had no card in is not asked again. Saved
        sign-ins stay.
        """
        if name in self._open:
            delete(self._open.pop(name))
        return self.get(name)

    def dispose(self) -> None:
        """Every page must be gone before this, or the sign-in may not be
        saved."""
        for profile in self._open.values():
            delete(profile)
        self._open.clear()


def inner_frames(frame) -> list:
    return [
        f for child in frame.children() for f in (child, *inner_frames(child))
    ]


def _reply_callback(loop, future):
    """Complete the waiting task on its own loop unless it was cancelled."""

    def reply(value: object) -> None:
        def settle() -> None:
            if not future.done():
                future.set_result(value)

        try:
            loop.call_soon_threadsafe(settle)
        except RuntimeError:
            pass  # the program is closing

    return reply


class EmbeddedDriver(QObject, Driver):
    """Lets the background thread use the built-in browser, which lives in the
    main thread."""

    _run = Signal(object)

    def __init__(self, tab: WebTab) -> None:
        QObject.__init__(self)
        self.tab = tab
        self._run.connect(
            lambda work: work(), Qt.ConnectionType.QueuedConnection
        )
        self._main = threading.get_ident()

    async def _ask(self, work) -> object:
        """Run work(reply) in the main thread and wait for it to call
        reply(value)."""
        assert threading.get_ident() != self._main
        loop = asyncio.get_running_loop()
        future = loop.create_future()

        reply = _reply_callback(loop, future)

        def guarded() -> None:
            if self.tab.site_page is None:
                reply(TabClosed())
                return
            try:
                work(self.tab.site_page, reply)
            except RuntimeError:  # the page went away
                reply(PageBusy())

        self._run.emit(guarded)
        try:
            value = await asyncio.wait_for(future, 10)
        except TimeoutError:
            raise PageBusy from None  # the page moved on before answering
        if isinstance(value, Exception):
            raise value
        return value

    async def url(self) -> str:
        return await self._ask(lambda page, reply: reply(page.url().toString()))

    async def frames(self) -> list[str]:
        def work(page, reply) -> None:
            reply(
                [
                    f.url().host()
                    for f in inner_frames(page.mainFrame())
                    if f.url().host()
                ]
            )

        return await self._ask(work)

    async def call(self, frame: str, function: str, *args) -> object:
        code = script(function, args)

        def work(page, reply) -> None:
            where = page.mainFrame()
            if frame:
                where = next(
                    (f for f in inner_frames(where) if f.url().host() == frame),
                    None,
                )
                if where is None:
                    reply(PageBusy())
                    return
            where.runJavaScript(code, WORLD, reply)

        return unpack(await self._ask(work))
