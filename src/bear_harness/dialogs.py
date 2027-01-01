"""Website creation and the searchable Settings dialog."""

from __future__ import annotations

import re
from dataclasses import dataclass

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .background import Task
from .hdl import STANDARDS, HdlSettings, program_version
from .preferences import set_theme_mode, theme_mode
from .settings_pages import (
    MCP_EXAMPLE,
    SettingsPagesMixin,
    _layout,
    _mcp_config,
    _wrapped,
)
from .sites import Site, SiteError, home, site_names
from .theme import M, S, label, refresh_state, row


@dataclass(frozen=True)
class _Update:
    """Immutable inputs for the worker. No Qt objects cross the thread
    boundary."""

    site: Site
    new_site: bool = False
    save_site: bool = True
    hdl: HdlSettings | None = None
    check_program: bool = False
    servers: str | None = None
    theme: str | None = None

    def check(self) -> None:
        if self.new_site and self.site.name in site_names():
            raise ValueError(
                f"There is already a website named {self.site.name}."
            )
        if self.servers is not None:
            _mcp_config(self.servers)
        if self.check_program and self.hdl:
            program_version(self.hdl.hcomp)

    def write(self) -> None:
        if self.save_site:
            self.site.save()
        if self.hdl:
            self.hdl.save()
        if self.servers is not None:
            path = home() / "mcp.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(self.servers, encoding="utf-8")


class _Dialog(QDialog):
    applied = Signal()

    def __init__(self, parent, title: str, width: int) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(width)
        self.problem = label()
        self.problem.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.problem.setWordWrap(True)
        self.problem.setProperty("state", "fail")
        self.problem.hide()
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(*([S["dialog-margin"]] * 4))
        self.body.setSpacing(S["gap"])
        self._pending: _Update | None = None
        self._writing = False
        self._timeout = QTimer(self, singleShot=True, interval=M["outcome-ms"])
        self._timeout.timeout.connect(self._restore)

    def finish(self, accept: str, *, offer_apply=False) -> None:
        kinds = QDialogButtonBox.StandardButton
        self.buttons = QDialogButtonBox(kinds.Ok | kinds.Cancel)
        self._accept = accept
        self.ok = self.buttons.button(kinds.Ok)
        self.ok.setDefault(True)
        self.ok.setText(accept)
        self.ok.setProperty("primary", True)
        self.other = (
            self.buttons.addButton(kinds.Apply) if offer_apply else None
        )
        if self.other:
            self.other.clicked.connect(lambda: self._begin(close=False))
        self.buttons.accepted.connect(self._begin)
        self.buttons.rejected.connect(self.reject)
        self.body.addWidget(self.problem)
        self.body.addWidget(self.buttons)

    def _update(self) -> _Update:
        raise NotImplementedError

    def _restore(self) -> None:
        self.ok.setText(self._accept)
        refresh_state(self.ok, "")
        if self.other:
            self.other.setText("Apply")
            refresh_state(self.other, "")

    def _error(self, message: str) -> None:
        self.problem.setText(f"✕ {message}")
        self.problem.show()

    def _enable(self, ready: bool) -> None:
        self.content.setEnabled(ready)
        self.ok.setEnabled(ready)
        if self.other:
            self.other.setEnabled(ready)

    def apply(self) -> None:
        """Programmatic save without an event loop. Dialog buttons use
        _begin."""
        update = self._update()
        update.check()
        update.write()
        self._saved(update)

    def _try(self) -> None:
        self.problem.hide()
        try:
            self.apply()
        except (SiteError, ValueError, OSError) as e:
            self._error(str(e))
        else:
            self.accept()

    def _begin(self, close: bool = True) -> None:
        if self._pending:
            return
        self._timeout.stop()
        self._restore()
        self.problem.hide()
        try:
            update = self._update()
        except (SiteError, ValueError, OSError) as e:
            self._error(str(e))
            return

        self._pending = update
        self._close = close
        self._action = self.ok if close else self.other
        self._action.setText("◐ Checking…")
        refresh_state(self._action, "busy")
        self._enable(False)
        Task().start(update.check, self._checked)

    def reject(self) -> None:
        if not self._writing:
            self._pending = None
            super().reject()

    def _checked(self, _result, error: str) -> None:
        if not self._pending:
            # Cancel during a slow hcomp check must never save the draft.
            return
        if error:
            self._finished(None, error)
            return
        self._writing = True
        self._action.setText("◐ Saving…")
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setEnabled(
            False
        )
        Task().start(self._pending.write, self._finished)

    def _finished(self, _result, error: str) -> None:
        self._writing = False
        update, self._pending = self._pending, None
        self._enable(True)
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setEnabled(
            True
        )
        if error:
            self._action.setText("✕ Not saved")
            refresh_state(self._action, "fail")
            self._error(error)
        else:
            self._saved(update)
            if self._close:
                self.accept()
                return
            self._action.setText("✓ Done")
            refresh_state(self._action, "pass")
        self._timeout.start()

    def _saved(self, update: _Update) -> None:
        self.site = update.site
        self.applied.emit()


class AddSite(_Dialog):
    def __init__(self, parent) -> None:
        super().__init__(parent, "Add website", S["side-panel"] + S["card-min"])
        self.site: Site | None = None
        self.name = QLineEdit()
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://")
        self.content = QWidget()
        form = _layout(QFormLayout(self.content))
        form.addRow("Name", self.name)
        form.addRow("Address", self.url)
        self.work = QCheckBox(
            "I sign in with a smart card or my Windows work account"
        )
        self.work.setToolTip("The website then opens in its own Edge window")
        form.addRow("", self.work)
        self.body.addWidget(self.content)
        self.body.addWidget(
            _wrapped(
                "Check that the website and your employer allow this use. "
                "Project files the AI reads are sent to the website."
            )
        )
        self.finish("Add")

    def _update(self) -> _Update:
        name = re.sub(
            r"[^a-z0-9_-]+", "-", self.name.text().strip().lower()
        ).strip("-")
        if not name:
            raise ValueError("Enter a name.")
        url = self.url.text().strip()
        site = Site(
            name=name,
            url=url if "://" in url else f"https://{url}",
            open_in="edge" if self.work.isChecked() else "app",
        )
        return _Update(site, new_site=True)


def _read_settings():
    path = home() / "mcp.json"
    problem = ""
    try:
        servers = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        servers = MCP_EXAMPLE
    except (OSError, UnicodeError) as error:
        servers = ""
        problem = f"Could not read MCP servers. Check {path}. {error}"
    return theme_mode(), HdlSettings.load(), path, servers, problem


class Settings(SettingsPagesMixin, _Dialog):
    def __init__(self, parent, site: Site, *, load_async: bool = False) -> None:
        super().__init__(parent, "Settings", 2 * S["side-panel"])
        self.site = site
        self.tools_changed = self.site_changed = False

        self._navigation()
        self._pages(site)
        self.pages.setCurrentRow(0)
        self.search.textChanged.connect(self._filter)
        side = _layout(QVBoxLayout())
        side.addWidget(self.search)
        side.addWidget(self.pages)
        self.content = QWidget()
        self.content.setLayout(
            row(side, self.stack, self.empty, spacing=S["gap-group"])
        )
        self.body.addWidget(self.content)
        self.finish("OK", offer_apply=True)
        if load_async:
            self._enable(False)
            self.ok.setText("◐ Loading…")
            refresh_state(self.ok, "busy")
            Task().start(_read_settings, self._loaded)
        else:
            self._loaded(_read_settings(), "")

    def _navigation(self):
        self.search = QLineEdit(placeholderText="Search settings")
        self.search.setAccessibleName("Search settings")
        self.search.setFixedWidth(S["card-min"])
        QShortcut(QKeySequence.StandardKey.Find, self, activated=self._find)
        self.pages = QListWidget()
        self.pages.setAccessibleName("Settings pages")
        self.pages.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.pages.currentRowChanged.connect(self._select)
        self.pages.setFixedWidth(S["card-min"])
        self.stack = QStackedWidget()
        self.empty = _wrapped(
            "No matching settings. Clear the search to see all pages."
        )
        self.empty.hide()
        self._keywords: list[str] = []

    def _pages(self, site):
        self._page(
            "Appearance", self._appearance(), "system light dark colours colors"
        )
        self._page("Website", self._website(site), site.name)
        self._page(
            "MCP servers",
            self._servers(),
            "tools configuration json git read write",
        )
        self._page("HDL tools", self._hdl_page(), "compile hcomp standard")

    def _loaded(self, settings, error: str) -> None:
        self._restore()
        if error:
            self._error(f"Could not read settings. {error}")
            return
        (
            self.theme_mode,
            self.hdl_before,
            self.mcp_file,
            self.mcp_before,
            problem,
        ) = settings
        self.theme.setCurrentText(self.theme_mode.title())
        self.mcp.setPlainText(self.mcp_before)
        self.hcomp.setText(self.hdl_before.hcomp)
        self.standard.setCurrentIndex(
            list(STANDARDS).index(self.hdl_before.standard)
        )
        self.check_edits.setChecked(self.hdl_before.check_edits)
        self._enable(True)
        if problem:
            self._error(problem)
        self.search.setFocus()

    def _find(self) -> None:
        self.search.setFocus()
        self.search.selectAll()

    def _page(self, title: str, widget: QWidget, keywords: str) -> None:
        text = [
            w.text()
            for kind in (QLabel, QCheckBox)
            for w in widget.findChildren(kind)
        ]
        self._keywords.append(" ".join([title, keywords, *text]).casefold())
        self.stack.addWidget(widget)
        self.pages.addItem(title)

    def _select(self, index: int) -> None:
        if index >= 0:
            self.stack.setCurrentIndex(index)

    def _filter(self, text: str) -> None:
        matches = [
            i
            for i, words in enumerate(self._keywords)
            if all(term in words for term in text.casefold().split())
        ]
        for i in range(self.pages.count()):
            self.pages.setRowHidden(i, i not in matches)
        if self.pages.currentRow() not in matches:
            self.pages.setCurrentRow(matches[0] if matches else -1)
        self.empty.setVisible(not matches)
        self.stack.setVisible(bool(matches))

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape and self.search.text():
            self.search.clear()
        else:
            super().keyPressEvent(event)

    def _update(self) -> _Update:
        hdl = HdlSettings(
            self.hcomp.text().strip().strip('"'),
            list(STANDARDS)[self.standard.currentIndex()],
            self.check_edits.isChecked(),
        )
        text = self.mcp.toPlainText()
        site = self._changed_site()
        return _Update(
            site,
            save_site=site != self.site,
            hdl=hdl if hdl != self.hdl_before else None,
            check_program=bool(
                hdl.hcomp and hdl.hcomp != self.hdl_before.hcomp
            ),
            servers=text if text != self.mcp_before else None,
            theme=self.theme.currentText().lower(),
        )

    def _changed_site(self) -> Site:
        if self.site.open_in == "api":
            return self.site  # its page has nothing to fill in
        values = {k: f.text().strip() for k, f in self.fields.items()}
        values |= {
            "submit": self.sending.submit,
            "max_chars": self.max_chars.value(),
            "stable_seconds": self.stable.value(),
        }
        old = vars(self.site)
        hosts = old["hosts"] if values["url"] == old["url"] else []
        return Site(**(old | values | {"hosts": hosts}))

    def _saved(self, update: _Update) -> None:
        self.site_changed = update.save_site
        self.tools_changed = bool(update.hdl or update.servers is not None)
        if update.hdl:
            self.hdl_before = update.hdl
        if update.servers is not None:
            self.mcp_before = update.servers
        if update.theme and update.theme != self.theme_mode:
            self.theme_mode = update.theme
            set_theme_mode(self.theme_mode)
        super()._saved(update)
