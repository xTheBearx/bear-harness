"""Settings page controls, site selectors, MCP access and HDL selection."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QLineEdit,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .hdl import STANDARDS
from .send_switch import SendSwitch, send_note
from .sites import PROGRAM, Site
from .theme import Options, S, button, code_font, label, refresh_state, row

MCP_EXAMPLE = """{
  "mcpServers": {
  }
}
"""


def _mcp_config(text: str) -> dict:
    """Do not silently drop duplicate keys when editing a user's
    configuration."""

    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError(
                "MCP servers: remove duplicate keys before continuing."
            )
        return result

    try:
        data = json.loads(text, object_pairs_hook=unique)
    except json.JSONDecodeError as e:
        raise ValueError(f"MCP servers: line {e.lineno}: {e.msg}") from e
    except RecursionError as e:
        raise ValueError("MCP servers: the JSON is nested too deeply.") from e
    if not isinstance(data, dict) or not isinstance(
        data.get("mcpServers"), dict
    ):
        raise ValueError('MCP servers: "mcpServers" must be an object.')
    return data


def _git_server(write: bool) -> dict:
    # The client starts servers in each project's folder. Isolated mode keeps
    # project modules off sys.path while loading the installed Bear Harness.
    args = ["-I", "-m", "bear_harness.git_mcp"]
    if write:
        args.append("--allow-write")
    return {"command": sys.executable, "args": args}


def _wrapped(text: str):
    out = label(text, dim=True)
    out.setWordWrap(True)
    return out


def _layout(layout):
    layout.setSpacing(S["gap"])
    layout.setContentsMargins(0, 0, 0, 0)
    return layout


def _no_website(site: Site) -> str:
    """What to say of an agent that has no website."""
    works, has = "works through an API", "model, key"
    if site.open_in == PROGRAM:
        works, has = "is a program on this computer", "command, model"
    return (
        f"The agent in front {works}. Its {has} and cost are on the About "
        "page of the Assistant panel. Choose a website agent to see its "
        "website here."
    )


class SettingsPagesMixin:
    """Create the individual pages in the Settings dialog."""

    def _appearance(self) -> QWidget:
        self.theme = Options(["System", "Light", "Dark"], name="Theme")
        page = QWidget()
        form = _layout(QFormLayout(page))
        form.addRow("Theme", self.theme)
        form.addRow(
            "",
            _wrapped(
                "System follows the light or dark theme of your computer."
            ),
        )
        return page

    def _website(self, site: Site) -> QWidget:
        if site.pageless:
            return _wrapped(_no_website(site))
        page = QWidget()
        form = _layout(QFormLayout(page))
        form.addRow("Website", label(site.name))
        self.sending = SendSwitch()
        self.sending.show_site(site)
        form.addRow("Who presses send", self.sending)
        note = _wrapped(send_note(site))
        self.sending.chosen.connect(
            lambda submit: note.setText(send_note(site, submit))
        )
        form.addRow("", note)
        self._selectors(site, form)
        self.max_chars = QSpinBox(
            minimum=6000, maximum=1_000_000, singleStep=1000
        )
        self.max_chars.setValue(site.max_chars)
        form.addRow("Longest message", self.max_chars)
        self.stable = QDoubleSpinBox(
            minimum=0.5, maximum=60, singleStep=0.5, suffix=" s"
        )
        self.stable.setValue(site.stable_seconds)
        form.addRow("Reply is done after", self.stable)
        return page

    def _selectors(self, site, form):
        self.fields: dict[str, QLineEdit] = {}
        for key, title in (
            ("url", "Address"),
            ("input", "Message box selector"),
            ("send", "Send button selector"),
            ("reply", "Reply text selector"),
            ("busy", "Still-writing selector"),
            ("auth_servers", "Windows sign-in hosts"),
        ):
            self.fields[key] = QLineEdit(str(getattr(site, key)))
            self.fields[key].setCursorPosition(0)
            form.addRow(title, self.fields[key])
        self.fields["busy"].setPlaceholderText("Shown only while the AI writes")
        self.fields["auth_servers"].setPlaceholderText(
            "*.corp.example (takes effect on restart)"
        )

    def _servers(self) -> QWidget:
        self._mcp_editor()
        servers = QWidget()
        layout = _layout(QVBoxLayout(servers))
        self.git_access = Options(
            ["Read only", "Read and write"], name="Git access"
        )
        self.git_add = button("Add Git server", self._add_git_server)
        self.git_notice = _wrapped("")
        self.git_access.currentIndexChanged.connect(self._access_changed)
        self.mcp.textChanged.connect(self._sync_git)
        self._sync_git()
        layout.addLayout(
            row(label("Git access"), self.git_access, self.git_add, None)
        )
        layout.addWidget(self.git_notice)
        layout.addWidget(
            _wrapped(
                "Enter MCP servers as JSON. Use ${NAME} to read an "
                "environment variable "
                "instead of storing a token here."
            )
        )
        layout.addWidget(self.mcp)
        return servers

    def _mcp_editor(self):
        self.mcp = QPlainTextEdit()
        self.mcp.setAccessibleName("MCP server configuration")
        self.mcp.setToolTip(
            "Model Context Protocol servers provide additional tools for "
            "the AI."
        )
        self.mcp.setTabChangesFocus(True)
        self.mcp.setFont(code_font())

    def _sync_git(self) -> None:
        """Only manage entries that exactly match one of our two presets."""
        try:
            servers = _mcp_config(self.mcp.toPlainText())["mcpServers"]
        except ValueError:
            # Keep free-form editing possible. Add validates before changing it.
            servers = {}
        present = "git" in servers
        self._git_mode = next(
            (i for i in (0, 1) if servers.get("git") == _git_server(bool(i))),
            None,
        )
        self._git_custom = present and self._git_mode is None
        self.git_add.setEnabled(not present)
        self.git_add.setToolTip(
            "A server named git is already listed."
            if present
            else "Add Git for the open project"
        )
        self.git_access.setEnabled(not self._git_custom)
        self.git_access.setToolTip(
            "Edit the custom Git entry below." if self._git_custom else ""
        )
        if self._git_mode is not None:
            self.git_access.setCurrentIndex(self._git_mode)
        self._access_changed()

    def _access_changed(self) -> None:
        mode = self.git_access.currentIndex()
        if self._git_mode is not None and mode != self._git_mode:
            self._add_git_server()
            return
        if self._git_custom:
            text = (
                "A custom server named git is already listed. Edit its "
                "settings in the JSON."
            )
        elif mode:
            text = (
                "⚠ The AI can change files, discard edits and push commits. "
                "Review each call."
            )
        else:
            text = (
                "Let the assistant inspect changes and history in the open "
                "project."
            )
        self.git_notice.setText(text)
        refresh_state(
            self.git_notice, "warn" if mode and not self._git_custom else ""
        )

    def _add_git_server(self) -> None:
        try:
            data = _mcp_config(self.mcp.toPlainText())
            servers = data["mcpServers"]
            if "git" in servers and servers["git"] not in (
                _git_server(False),
                _git_server(True),
            ):
                raise ValueError(
                    "A custom Git server already exists. Rename it first."
                )
            servers["git"] = _git_server(bool(self.git_access.currentIndex()))
            text = (
                json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False)
                + "\n"
            )
        except (ValueError, RecursionError) as error:
            self._error(str(error))
            return
        self.problem.hide()
        # One undo restores the exact JSON, including its original formatting.
        cursor = self.mcp.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.insertText(text)

    def _hdl_page(self) -> QWidget:
        self.hcomp = QLineEdit()
        self.hcomp.setAccessibleName("hcomp program")
        self.hcomp.setPlaceholderText("Not linked")
        self.standard = Options(list(STANDARDS.values()), name="VHDL standard")
        self.check_edits = QCheckBox(
            "Check VHDL and Verilog after each change by the AI"
        )
        page = QWidget()
        form = _layout(QFormLayout(page))
        form.addRow(
            _wrapped(
                "Link hcomp to compile and simulate your files. HDL "
                "Validator includes it "
                "in resources/tools/hdl-compile."
            )
        )
        form.addRow(
            "hcomp program", row(self.hcomp, button("Browse…", self._browse))
        )
        form.addRow("VHDL standard", self.standard)
        form.addRow("", self.check_edits)
        form.addRow(
            _wrapped(
                "Checking reads the project files. Simulation runs the "
                "design and asks for "
                "your approval. Start a new chat to use the new settings."
            )
        )
        return page

    def _browse(self) -> None:
        start = (
            str(Path(self.hcomp.text()).parent)
            if self.hcomp.text()
            else str(Path.home())
        )
        kinds = (
            "hcomp (hcomp*.exe);;Programs (*.exe)" if os.name == "nt" else ""
        )
        dialog = QFileDialog(self, "Link hcomp", start, kinds)
        dialog.setOption(QFileDialog.Option.DontUseNativeDialog)
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.fileSelected.connect(self.hcomp.setText)
        dialog.open()
