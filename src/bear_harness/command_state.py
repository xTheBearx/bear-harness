"""Which commands can be used now, and why the others cannot."""

from __future__ import annotations

from .preferences import theme_mode
from .ui import AT_WORK

WAIT = "Wait until no agent is at work, or press Stop."


class CommandState:
    """Looked at each time a menu opens or the window changes."""

    def refresh(self):
        w = self.host
        pane = w.panes.currentWidget()
        code = pane is w.editor
        w.editor.bar.menus.setEnabled(code)
        w.editor.bar.refresh()
        self._checked_views(pane, code)
        self._file_state(w, pane, code)
        self._browser_state(w)
        self._agent_state(w)
        self._assistant_state(w, code)
        for key in ("in", "out", "reset"):
            self.can(key, code, "Open Code first.")
        for forward, key in ((False, "back"), (True, "forward")):
            there = w.tabs.destination(forward) is not None
            self.can(key, there, f"There is no page to go {key} to.")

    def can(self, key: str, ok: bool, why: str) -> None:
        """Grey a command that cannot be used, and say why."""
        action = self.commands[key]
        action.setEnabled(ok)
        action.setToolTip("" if ok else why)  # empty stands for its title

    def _file_state(self, w, pane, code):
        self.can("project", not w.agents_busy, WAIT)
        self.can("open", w.project is not None, "Open a project folder first.")
        closed = bool(w.editor.closed_files)
        self.can("reopen", closed, "No file was closed.")
        busy = pane is w.browser and w._busy
        self.can(
            "close",
            w.editor.can_close()
            if code
            else pane in (w.debug, w.browser, w.help) and not busy,
            AT_WORK if busy else "There is no tab to close here.",
        )
        self.can(
            "settings",
            not w.agents_busy and w.site is not None,
            WAIT if w.agents_busy else "Add a website first.",
        )

    def _assistant_state(self, w, code):
        chosen = code and w.editor.tree.currentIndex().isValid()
        self.can("attach", chosen, "Choose a file in the project first.")
        for key, press in (
            ("send", w.assistant.send_button),
            ("stop", w.assistant.stop_button),
        ):
            self.can(key, press.isEnabled(), press.toolTip())

    def _browser_state(self, w):
        browser = w.browser
        page, seen = "Open a website in this window first.", browser.strip
        reset = w.assistant.reset
        self.can(
            "chat",
            reset.isEnabled() and w.site is not None,
            reset.toolTip() if w.site else "Add a website first.",
        )
        self.commands["retry"].setText(browser.retry.text())
        there = not browser.retry.isHidden()
        self.can(
            "retry",
            browser.retry.isEnabled() and there,
            browser.retry.toolTip() if there else page,
        )
        for key in ("address", "page-back", "reload"):
            self.can(key, browser.web is not None, page)
        for key in ("detect", "outlines"):
            self.can(key, not seen.isHidden(), page)
        for key, (_, _, pick) in browser.parts.items():
            able = not seen.isHidden() and pick.isEnabled()
            self.can(
                "pick-" + key, able, page if seen.isHidden() else pick.toolTip()
            )

    def _checked_views(self, pane, code):
        w, actions = self.host, self.commands
        for action in self.editing:
            action.setEnabled(code)
            action.setToolTip("" if code else "Open Code first.")
        for name, page in (
            ("agents", w.agents),
            ("code", w.editor),
            ("browser", w.browser),
            ("debug", w.debug),
            ("git", w.git),
        ):
            actions[name].setChecked(page is pane)
        actions[theme_mode()].setChecked(True)
        actions["files"].setChecked(w.editor.files_visible())
        actions["assistant"].setChecked(not w.assistant.isHidden())
        actions["words"].setChecked(w.debug.words.isChecked())
        actions["outlines"].setChecked(w.browser.outlines.isChecked())
