"""Choose who presses a website's send button, and say what to check first."""

from __future__ import annotations

from PySide6.QtCore import Signal

from .sites import PROGRAM, Site
from .theme_style import Options

WHO = {"manual": "You", "auto": "Bear Harness"}


def send_note(site: Site | None, submit: str = "") -> str:
    """What to know about sending on a website, for the line near the
    switch."""
    if site and site.open_in == PROGRAM:
        return "This program takes each message at once, so nobody sends it."
    if site and site.pageless:
        return "An API takes each message at once, so there is no send button."
    if site and site.name == "duck":
        return (
            "Duck.ai's terms (25 December 2026) prohibit \"automated "
            'querying", so keep pressing Ask yourself there.'
        )
    if (submit or (site.submit if site else "manual")) == "auto":
        return (
            "Messages go out by themselves. Some websites' terms restrict "
            "automated use, so check that this one allows it."
        )
    return (
        "Each message waits on the page until you press send there. Some "
        "websites' terms restrict automated use, so check them before you "
        "let Bear Harness do it."
    )


class SendSwitch(Options):
    """Shows the setting of one website. All its agents share it."""

    chosen = Signal(str)  # what the user chose: a key of WHO

    def __init__(self) -> None:
        super().__init__(list(WHO.values()), name="Who presses send")
        self._quiet = False
        self.currentIndexChanged.connect(self._changed)
        self.show_site(None)

    @property
    def submit(self) -> str:
        return list(WHO)[self.currentIndex()]

    def show_site(self, site: Site | None) -> None:
        self._quiet = True
        self.setCurrentIndex(list(WHO).index(site.submit if site else "manual"))
        self._quiet = False
        carried = bool(site) and site.open_in == "copy"
        page = bool(site) and not (site.pageless or carried)
        self.setEnabled(page)
        self.setToolTip(
            "You carry the messages to this website yourself."
            if carried
            else "Counts for all chats with this website, from the next message"
        )

    def _changed(self, _index: int) -> None:
        if not self._quiet:
            self.chosen.emit(self.submit)
