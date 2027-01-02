"""The window with what agents changed in their copies.

Only here does something of a copy get into the project, and only what the
user ticked.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QSplitter

from .copy_merge import CLASH, Answer, Item
from .copy_shelf import CopyInfo
from .copy_table import FileRow, FileTable
from .copy_view import CopyHead, CopyView, ask_to_throw, files
from .frames import Framed
from .theme import S, allow, button, elided, refresh_state

NOTHING = "Nothing in this copy is new to the project."
NO_COPY = (
    "No agent has a copy of this project yet. Turn it on in the settings of "
    "an agent. The copy is made with its next request."
)
LOOKING = "◐ Looking at the files…"
AT_WORK = "⚠ {name} is at work in this copy. Wait until it is done."


class CopyWindow(Framed):
    """``host`` is the main window. It asks for what is done here."""

    def __init__(self, host, infos: dict[str, CopyInfo], first: str) -> None:
        super().__init__(host, "Project copies")
        self.host = host
        self.infos: dict[str, CopyInfo] = {}
        self.items: list[Item] = []
        self.answers: dict[str, Answer] = {}
        self.busy = False  # waits for the background
        self.can_undo = False
        self.head, self.table, self.view = CopyHead(), FileTable(), CopyView()
        self.head.chosen.connect(self._look)
        self.table.chosen.connect(self._show_file)
        self.table.ticked.connect(self.refresh)
        self.view.settled.connect(self._settled)
        self._lay_out()
        self._buttons()
        self.resize(S["page-fit"], 2 * S["side-panel"])
        self.show_copies(infos, first)
        self._fill()
        self.table.setFocus()

    def _lay_out(self) -> None:
        both = QSplitter(Qt.Orientation.Horizontal)
        both.setChildrenCollapsible(False)
        both.addWidget(self.table)
        both.addWidget(self.view)
        both.setStretchFactor(0, 2)
        both.setStretchFactor(1, 3)
        both.setSizes([S["page-fit"] * 2 // 5, S["page-fit"] * 3 // 5])
        self.body.addWidget(self.head)
        self.body.addWidget(both, 1)

    def _buttons(self) -> None:
        self.state = elided()
        self.ignored = button(
            "Ignored files…", lambda: self.host.choose_ignored(self.id)
        )
        self.ignored.setToolTip(
            "Choose files that Git ignores and the copies need all the same"
        )
        self.undo = button("Undo", self._undo)
        self.undo.setToolTip("Take the last files out of the project again")
        self.away = button("Throw away…", self._throw_away)
        self.bring = button("Bring in", self._bring, primary=True)
        close = button("Close", self.reject)
        self.add_buttons(
            self.state, self.undo, self.ignored, self.away, self.bring, close
        )

    # --- which copy -----------------------------------------------------------

    @property
    def id(self) -> str:
        return self.head.id

    @property
    def info(self) -> CopyInfo | None:
        return self.infos.get(self.id)

    def show_copies(self, infos: dict[str, CopyInfo], first: str = "") -> None:
        """Bring the list of copies up to date."""
        before, self.infos = self.id, infos
        titles = {number: self._title(one) for number, one in infos.items()}
        self.head.offer(titles, first or before)
        if self.id != before:
            self._look()
        self.refresh()

    def _title(self, info: CopyInfo) -> str:
        name = self.host.owner_of(info.id) or f"{info.agent} (removed)"
        return f"{name}: {files(len(info.changed))}"

    def _look(self) -> None:
        """Ask for the files of the copy that is chosen."""
        self.items, self.answers, self.can_undo = [], {}, False
        self.table.left_out.clear()
        if self.id:
            self.look_again()
        self._fill()

    def look_again(self) -> None:
        self.busy = True
        self.host.look_at_copy(self.id)
        self.refresh()

    def show_items(self, number: str, items: list[Item]) -> None:
        """What was decided stays, for files that are still the same."""
        if number != self.id:
            return
        self.busy = False
        known = {(i.path, i.ours, i.theirs) for i in self.items}
        self.answers = {
            i.path: self.answers[i.path]
            for i in items
            if i.path in self.answers and (i.path, i.ours, i.theirs) in known
        }
        self.items = items
        self._fill()

    def _fill(self) -> None:
        name = self.table.current.name if self.table.current else ""
        again = next((i for i in self.items if i.name == name), None)
        self.table.current = again or next(iter(self.items), None)
        self.table.fill(
            [FileRow(i, self.answers.get(i.path)) for i in self.items]
        )
        self._show_file(self.table.current)
        self.refresh()

    # --- one file -------------------------------------------------------------

    def _show_file(self, item: Item | None) -> None:
        self.table.current = item
        if item:
            self.view.show_item(item, self.answers.get(item.path))
        elif not self.infos:
            self.view.say(NO_COPY)
        else:
            self.view.say(LOOKING if self.busy else NOTHING)

    def _settled(self, item: Item, answer: Answer) -> None:
        self.answers[item.path] = answer
        self.table.left_out.discard(item.name)
        clashes = (i for i in self.items if i.state == CLASH)
        rest = (i for i in clashes if i.path not in self.answers)
        self.table.current = next(rest, item)
        self._fill()

    # --- state ----------------------------------------------------------------

    def refresh(self) -> None:
        """Say how this copy stands, and what can be done with it."""
        info, count = self.info, len(self.table.chosen_items())
        name = self.host.at_work_in(self.id)
        problem = self._problem(name)
        self.head.show_info(info)
        free = bool(info) and not (name or self.busy)
        self.bring.setText(f"Bring in {files(count)}" if count else "Bring in")
        why = problem or self._why()
        allow(self.bring, free and bool(count) and not problem, why)
        for control in (self.away, self.ignored, self.undo):
            allow(control, free, why)
        self.undo.setVisible(self.can_undo)
        self._say_state(problem)

    def _problem(self, name: str) -> str:
        if self.info and self.info.problem:
            return f"✕ {self.info.problem}"
        return AT_WORK.format(name=name) if name else ""

    def _why(self) -> str:
        """What is missing before anything can be brought in."""
        if not self.info:
            return NO_COPY
        if self.busy:
            return "Wait until the files have been looked at."
        return "Tick the files to bring in."

    def _say_state(self, problem: str) -> None:
        now = self.state.text()
        if problem:
            self.say(problem, "fail" if problem.startswith("✕") else "warn")
        elif self.busy:
            self.say(LOOKING)
        elif now == LOOKING or now.endswith(AT_WORK[-20:]):
            self.say("")

    def say(self, text: str, tone: str = "") -> None:
        self.state.setText(text)
        refresh_state(self.state, tone)

    def refuse(self, number: str, why: str) -> None:
        """Something could not be done. The files may have changed."""
        if number == self.id:
            self.busy = False
            self.refresh()
            self.say(f"✕ {why}", "fail")

    # --- what the user does ---------------------------------------------------

    def _wait(self) -> None:
        self.busy = True
        self.refresh()

    def _bring(self) -> None:
        chosen = self.table.chosen_items()
        if self.host.bring_in(self.id, chosen, dict(self.answers)):
            self._wait()

    def brought(self, number: str, count: int) -> None:
        if number == self.id:
            self._done(True, f"✓ {files(count)} in the project changed")

    def undone(self, number: str) -> None:
        if number == self.id:
            self._done(False, "✓ The project is as it was before")

    def _done(self, can_undo: bool, words: str) -> None:
        self.can_undo = can_undo
        self.refresh()
        self.say(words, "pass")

    def _undo(self) -> None:
        if self.host.undo_bring(self.id):
            self._wait()

    def _throw_away(self) -> None:
        number = self.id

        def go(names: list[str]) -> None:
            self.host.throw_copy_away(number, names)
            self._wait()

        ask_to_throw(self, self.info, go)

    def done(self, result: int) -> None:
        self.host.copy_window = None
        super().done(result)
        self.deleteLater()

    def closeEvent(self, event) -> None:
        self.reject()
        event.accept()
