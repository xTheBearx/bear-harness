"""Settle lines that were changed in a copy and in the project."""

from __future__ import annotations

from PySide6.QtCore import Signal

from .copy_merge import Answer, Item
from .git_conflict_ui import GIT_WORDS
from .git_conflicts import ConflictEditor
from .tools import decode


class SettleClash(ConflictEditor):
    """The result is kept here. It goes into the project with the rest."""

    words = GIT_WORDS | {
        "ours": "In the project",
        "theirs": "In the copy",
        "base": "Before",
        "use_ours": "Use the project's",
        "use_theirs": "Use the copy's",
        "manual": "Keep this result",
        "manual_tip": "Bring this text into the project with the other files",
        "file_tip": "Take one of the two files as it is",
        "file_ours": "Keep the project's file",
        "file_theirs": "Take the copy's file",
        "file_delete": "Delete the file",
        "ours_tip": "The file as it is in the project now",
        "base_tip": "The file before both changes",
        "theirs_tip": "The file as the agent left it in its copy",
        "done": "✓ No marks are left. Look at the result, then keep it.",
    }
    settled = Signal(object, object)  # an Item and its Answer

    def __init__(self) -> None:
        super().__init__()
        self.item: Item | None = None
        self.commands["file_mark"].setVisible(False)
        self.resolve.connect(self._resolved)

    def show_item(self, item: Item, answer: Answer | None) -> None:
        """Show a clash, with what was decided before if there is something."""
        self.item = item
        read = {
            key: None if data is None else decode(data)
            for key, data in item.versions.items()
        }
        used = filter(None, (read[k] for k in ("working", "ours", "theirs")))
        self.encoding = next(used, ("", "utf-8"))[1]
        info = {key: text and text[0] for key, text in read.items()}
        if answer and answer.choice == "text":
            info["working"] = decode(answer.text)[0]
        info |= {"path": item.name, "version": "", "binary": item.binary}
        self.load(info)
        both = item.ours and item.theirs
        self.commands["file_delete"].setVisible(not both)

    def _resolved(self, payload: dict) -> None:
        choice, text = payload["choice"], b""
        if choice == "manual":
            choice = "text"
            try:
                text = payload["text"].encode(self.encoding)
            except UnicodeEncodeError:
                text = payload["text"].encode("utf-8")
        self.settled.emit(self.item, Answer(choice, text))
