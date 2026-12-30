"""Read patch details off the UI thread and display them in the Git pane."""

from __future__ import annotations

from PySide6.QtGui import QColor, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import QApplication, QPlainTextEdit

from .theme import C, S, changed, code_font
from .ui import clean

_EMPTY = {
    "changes": "Working tree clean. Saved edits will appear here.",
    "history": "No commits yet. Stage files in Changes and commit them first.",
    "branches": "No branches yet. Create a commit to start a branch.",
    "tags": "No tags yet. Choose New to tag a revision.",
    "stashes": "No stashes. Choose Stash to save your changes for later.",
    "remotes": "No remotes. Choose Add to connect another repository.",
}


def read_preview(repo, key, record):
    """Return patch text or the conflict stages for the requested row."""
    kind, value = key
    if kind == "conflict":
        return repo.run("conflict", path=value)
    head = ""
    if kind in ("history", "branches", "tags"):
        ref = record["hash"]
        detail = repo.run("show", ref=ref)
        commit = detail["commit"]
        head = (
            f"{commit['hash']}\n{commit['author']}   {commit['date']}\n"
            f"{commit['refs']}\n"
            f"\n{commit['message'].strip()}\n\n"
            + "\n".join(detail["files"])
            + "\n\n"
        )
        patch = repo.run("diff", mode="commit", ref=ref)
    elif kind == "stashes":
        patch = repo.run("diff", mode="stash", ref=value)
    else:
        patch = repo.run("diff", mode=kind, path=value)
    return (
        head
        + patch["text"]
        + ("\n… Diff truncated." if patch["truncated"] else "")
    )


class PatchColors(QSyntaxHighlighter):
    def highlightBlock(self, text):
        if text.startswith(("diff --git ", "@@", "+++ ", "--- ")):
            self.setFormat(0, len(text), QColor(C["accent"]))
        elif text.startswith(("+", "-")):
            style = QTextCharFormat()
            style.setForeground(QColor(C["pass" if text[0] == "+" else "fail"]))
            style.setBackground(
                QColor(C["added" if text[0] == "+" else "removed"])
            )
            self.setFormat(0, len(text), style)


class GitPreview(QPlainTextEdit):
    def __init__(self):
        super().__init__(readOnly=True)
        self.setTabChangesFocus(True)
        self.setAccessibleName("Git patch or details")
        self.setFont(code_font())
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.document().setDocumentMargin(S["gap-group"])
        self.colors = PatchColors(self.document())
        changed(QApplication.instance()).connect(self.colors.rehighlight)

    def show_empty(self, mode, query):
        self.setPlainText(
            "No matches. Clear the filter to see all entries."
            if query
            else _EMPTY[mode]
        )

    def show_remote(self, record):
        self.setPlainText(
            clean(f"Fetch    {record['url']}\nPush     {record['push_url']}")
        )
