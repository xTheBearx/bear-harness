"""Group and filter repository entries while keeping stable selection keys."""

from __future__ import annotations

import html

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QAbstractItemView, QTreeWidget, QTreeWidgetItem

from .theme import S, T
from .ui import clean

STATUS = {
    "M": "Modified",
    "A": "Added",
    "D": "Deleted",
    "?": "Untracked",
    "R": "Renamed",
    "C": "Copied",
    "T": "Type changed",
    "U": "Unmerged",
}
_GROUPS = {
    "conflict": "Conflicts",
    "staged": "Staged",
    "worktree": "Changes",
    "untracked": "Untracked",
}


def _change_groups(entries):
    groups = {kind: [] for kind in _GROUPS}
    for entry in entries:
        path = entry["path"]
        original = entry["original"]
        title = f"{original} → {path}" if original else path
        for kind, text in _changes(entry):
            groups[kind].append((path, title, text, entry))
    for kind, rows in groups.items():
        yield _GROUPS[kind], kind, rows


def _changes(entry):
    if entry["conflict"]:
        yield "conflict", "Conflict"
    elif entry["worktree"] == "?":
        yield "untracked", STATUS["?"]
    else:
        # A file can be staged and have additional unstaged edits.
        for kind, column in (("staged", "index"), ("worktree", "worktree")):
            code = entry[column]
            if code.strip():
                yield kind, STATUS.get(code, code)


def groups(mode, data):
    """Yield headings and rows for one section in display order."""
    if mode == "changes":
        yield from _change_groups(data["status"]["entries"])
    elif mode == "history":
        yield (
            "Commits",
            "history",
            [(e["hash"], e["subject"], e["short"], e) for e in data["history"]],
        )
    else:
        sections = {}
        for entry in data[mode]:
            text = entry.get("subject", entry.get("url", ""))
            group = mode.title()
            if mode == "branches":
                group = (
                    "Remote branches" if entry["remote"] else "Local branches"
                )
            name = entry["name"]
            title = ("✓ " if entry.get("current") else "") + name
            sections.setdefault(group, []).append((name, title, text, entry))
        for title, rows in sections.items():
            yield title, mode, rows


class GitTree(QTreeWidget):
    """Keep row keys and the records used by previews in sync with Qt."""

    def __init__(self):
        super().__init__(objectName="gitTree")
        self.items = []
        self.records = {}
        self.setAccessibleName("Git changes")
        self.setHeaderHidden(True)
        self.setUniformRowHeights(True)
        self.setRootIsDecorated(False)
        self.setIndentation(S["tree-indent"])
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def reset_rows(self):
        with QSignalBlocker(self):
            self.clear()
            self.items = []
            self.records = {}

    @staticmethod
    def key(item):
        return item.data(0, Qt.ItemDataRole.UserRole) if item else None

    def keys(self):
        return [
            self.key(item)
            for item in self.selectedItems()
            if self.key(item) and not item.isHidden()
        ]

    def select_key(self, key, *, fallback=False):
        with QSignalBlocker(self):
            for item in self.items:
                if self.key(item) == key:
                    self.setCurrentItem(item)
                    return
            if fallback and self.items:
                self.setCurrentItem(self.items[0])

    def set_rows(self, mode, data, query, selected):
        self.setAccessibleName("Git " + mode)
        with QSignalBlocker(self):
            self.reset_rows()
            for title, kind, rows in groups(mode, data):
                self._add_group(title, kind, rows, query.casefold())
            self.select_key(selected, fallback=True)
            return self.key(self.currentItem())

    def _add_group(self, title, kind, rows, query):
        items = []
        for value, caption, detail, record in rows:
            key = (kind, value)
            fields = (caption, detail, record.get("author", ""), value)
            if query and query not in " ".join(fields).casefold():
                continue
            item = QTreeWidgetItem()
            item.setData(0, Qt.ItemDataRole.UserRole, key)
            self.records[key] = record
            desc = (
                f"{detail}  {caption}"
                if kind == "history"
                else f"{caption}   {detail}"
            )
            item.setText(0, clean(desc).replace("\n", " "))
            item.setToolTip(0, html.escape(clean(desc)))
            items.append(item)
        if items:
            group = QTreeWidgetItem([f"{title.upper()}   {len(items)}"])
            group.setFlags(Qt.ItemFlag.ItemIsEnabled)
            font = self.font()
            font.setPixelSize(T["small"])
            font.setBold(True)
            group.setFont(0, font)
            self.addTopLevelItem(group)
            group.addChildren(items)
            group.setExpanded(True)
            self.items.extend(items)
