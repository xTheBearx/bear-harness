"""Coordinate Git tasks, cancellation, deferred work and feedback."""

from __future__ import annotations

from .background import Task
from .git_actions import TITLES
from .git_preview import read_preview
from .theme import S, refresh_state
from .ui import clean


class GitJobs:
    """Handle background callbacks on the Git pane's Qt thread."""

    def _reset_jobs(self):
        self._delay.stop()
        if self.repo and self.busy:
            self.repo.cancel()
        self._job = None
        self.busy = ""
        self.writing = False
        self._pending = self._again = False
        self._keep_notice = False
        self._spinner.stop()
        self.stop.hide()

    def _start(self, action, work, *, write=False, key=None):
        self._delay.stop()
        self.busy = action
        self.writing = write
        self._job = Task()
        self._cancel = False
        self._job_key = key if action == "preview" else None
        self.update_actions()
        if action != "preview":
            if not self._keep_notice:
                self._restore()
                button_key = key or action
                if button_key in self._buttons:
                    self._button_feedback = self._buttons[button_key]
                    refresh_state(self._button_feedback[0], "busy")
            self.stop.show()
            self._frame = 0
            self._tick()
            self._spinner.start()
            refresh_state(self.note, "busy")
        self._job.start(work, self._finished)

    def _tick(self):
        sign = "◐◓◑◒"[self._frame % 4]
        self._frame += 1
        if self._button_feedback and not self._keep_notice:
            control, title = self._button_feedback
            control.setText(f"{sign} {title.rstrip('…')}…")
        self.note.setText(f"{sign} {TITLES[self.busy].rstrip('…')}…")

    def _restore(self):
        self._feedback.stop()
        if self._button_feedback:
            control, title = self._button_feedback
            control.setText(title)
            refresh_state(control, "")
            self._button_feedback = None

    def _notice(self, text, error=False):
        self._message = clean(text.strip())
        self._last_error = error
        self.note.setText(
            ("✕ " if error else "✓ ") + self._message.split("\n")[0]
        )
        refresh_state(self.note, "fail" if error else "pass")
        self.actions["output"].setEnabled(True)

    def _finished(self, result, error):
        if self._closing or self.sender() is not self._job:
            return
        action, key, write = self.busy, self._job_key, self.writing
        self.busy = ""
        self._job = None
        self.writing = False
        self._spinner.stop()
        self.stop.hide()
        if self._cancel and error == "Git operation cancelled.":
            self._cancelled(write)
            return
        self._finish_feedback(action, error)
        if action == "preview":
            if key == self._selected and not self._again:
                self._display(key, result, error)
        elif write:
            self._written(action, result, error)
        else:
            self._refreshed(result, error)
        self._resume()

    def _refreshed(self, result, error):
        if error:
            self._keep_notice = False
            self._notice(error, True)
            if not self.status:
                self.start_title.setText("Cannot open Git for this project.")
                self.start_detail.setText(clean(error))
        else:
            self._loaded(result)

    def _resume(self):
        if self._again and not self.conflict.dirty():
            self._pending = self._again = False
            self.refresh(keep=self._keep_notice)
        elif self._pending and not self.busy:
            self._pending = False
            self._preview()
        self.update_actions()

    def _finish_feedback(self, action, error):
        if (
            self._button_feedback
            and action != "preview"
            and not self._keep_notice
        ):
            control, title = self._button_feedback
            control.setText("✕ Failed" if error else "✓ Done")
            refresh_state(control, "fail" if error else "pass")
            self._feedback.start()

    def _cancelled(self, write):
        self._restore()
        self._pending = self._again = self._keep_notice = False
        self._message = ""
        self.note.setText(clean(self.status.get("root", "")))
        refresh_state(self.note, "")
        if write:
            self.host.editor.refresh_files_async()
            self.refresh()
        self.update_actions()

    def _written(self, action, result, error):
        if not error:
            if action == "commit":
                self.message.clear()
                self.amend.setChecked(False)
            if action == "resolve":
                self.conflict.load({})
                self.detail.setCurrentWidget(self.preview)
        self._notice(
            error or result.get("message") or "Git command completed.",
            bool(error),
        )
        self.host.editor.refresh_files_async()
        if not self.conflict.dirty():
            self._again = True
            self._keep_notice = True

    def _preview(self):
        if not self.repo or self._closing or self.conflict.dirty():
            return
        if self.busy:
            self._pending = True
            return
        self._pending = False
        self._delay.stop()
        self.detail.setCurrentWidget(self.preview)
        self.preview.clear()
        self.open_file.setVisible(
            self.mode == "changes" and bool(self._selected)
        )
        if not self._selected:
            self.caption.setText(self.mode.title())
            self.preview.show_empty(self.mode, self.filter.text())
            return
        key = self._selected
        kind, value = key
        record = self.tree.records[key]
        self.caption.setText(clean(f"{kind.title()}   ·   {value}"))
        if kind == "remotes":
            self.preview.show_remote(record)
            return
        repo = self.repo
        self._start("preview", lambda: read_preview(repo, key, record), key=key)

    def _display(self, key, result, error):
        if error:
            self.preview.setPlainText(clean(error))
        elif key[0] == "conflict":
            self.conflict.load(result)
            self.detail.setCurrentWidget(self.conflict)
            if self.width() < S["page-fit"] - S["rail"]:
                self._fold(True)
        else:
            self.preview.setPlainText(clean(result) or "No textual changes.")

    def shutdown(self):
        self._closing = True
        self._spinner.stop()
        self._delay.stop()
        if self.repo and self.busy:
            self.repo.cancel()

    def _cancel_job(self):
        if self.repo and self.busy:
            self._cancel = True
            self.repo.cancel()
