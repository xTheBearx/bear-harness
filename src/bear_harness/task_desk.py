"""One short task list for each lead.

The lead and the user put tasks on it, and the agents under the lead take
them. A task belongs to one agent at a time. It is free again when that agent
stops, is closed or gets another lead, so no task is lost with its agent.
"""

from __future__ import annotations

import sqlite3
import time
from dataclasses import replace

from PySide6.QtCore import QObject, Signal

from .task_files import clashes
from .task_store import Task, TaskStore
from .tools import ToolError

MOST = 50  # tasks on one list that are not done
LONGEST_TASK = 500  # characters
LISTED = 20  # tasks that an agent is shown
SAME_FILES = """\
{who} task {id}, which names the same files: {files}. Look at what is in them \
now before you change them, and settle with {agent} who does what."""
TOLD_LEAD = """\
{name} took task {id}, and {who} task {other}. Both name these files: {files}. \
See to it that they do not do the same work or undo each other's."""


class TaskDesk(QObject):
    """It belongs to the background thread, like the post."""

    changed = Signal(object)  # all tasks of the project

    def __init__(self, post) -> None:
        super().__init__()
        self.post = post
        self.tasks: dict[int, Task] = {}

    @property
    def _store(self) -> TaskStore:
        return self.post.store.tasks

    def _tell(self) -> None:
        self.changed.emit(list(self.tasks.values()))

    def load(self) -> None:
        """Another project, or a new start: nobody works on a task yet."""
        found = self._store.tasks(self.post.project)
        self.tasks = {t.id: t for t in found}
        self._free([t for t in found if t.state == "taken"])
        self._tell()

    def move_to_new_store(self) -> None:
        for task in self.tasks.values():
            self._store.add(self.post.project, task)

    # --- lists ---------------------------------------------------------------

    def lists_of(self, name: str) -> list[str]:
        """The leads whose lists an agent uses: its own lead, and itself."""
        tree = self.post.tree
        own = [name] if tree.led_by(name) else []
        return tree.above(name)[:1] + own

    def of(self, lead: str, *states: str) -> list[Task]:
        return [
            t
            for t in self.tasks.values()
            if t.lead == lead and (not states or t.state in states)
        ]

    def read(self, name: str) -> str:
        """The lists of an agent, in words for it."""
        parts = []
        for lead in self.lists_of(name):
            whose = "Your own list" if lead == name else f"The list of {lead}"
            left = self.of(lead, "free", "taken")
            lines = [self._line(t, name) for t in left[:LISTED]]
            if more := len(left) - LISTED:
                lines += [f"and {more} more"] if more > 0 else []
            done = len(self.of(lead, "done"))
            parts.append(
                "\n".join([f"{whose}, {done} done:", *(lines or ["- empty"])])
            )
        if not parts:
            raise ToolError("You have no lead and lead nobody, so no list.")
        return "\n\n".join(parts)

    @staticmethod
    def _line(task: Task, name: str) -> str:
        who = "you have it" if task.agent == name else f"{task.agent} has it"
        state = "free" if task.state == "free" else who
        files = f" [files: {task.files}]" if task.files else ""
        return f"- {task.id}: {task.text}{files} ({state})"

    # --- what agents do ------------------------------------------------------

    def add(self, lead: str, text: str, files: str = "") -> Task:
        """Raises ToolError."""
        text = " ".join(text.split())
        if not text or len(text) > LONGEST_TASK:
            raise ToolError(
                f"Describe the task in 1 to {LONGEST_TASK} characters."
            )
        if len(self.of(lead, "free", "taken")) >= MOST:
            raise ToolError(f"The list has {MOST} open tasks. Finish some.")
        new = Task(lead, text, files=files)
        try:
            task = self._store.add(self.post.project, new)
        except (sqlite3.Error, OSError) as e:
            raise ToolError(f"The task could not be saved: {e}") from e
        self.tasks[task.id] = task
        self._tell()
        return task

    def add_own(self, name: str, text: str, files: str = "") -> str:
        """A lead puts a task on its list."""
        if not self.post.tree.led_by(name):
            raise ToolError("Only a lead has a list of its own.")
        task = self.add(name, text, files)
        return (
            f"Task {task.id} is on your list. Nobody is told by that. Once "
            "the list is ready, write to your agents that they take tasks "
            "from it."
        )

    def set_state(self, name: str, number: int, state: str, text: str) -> str:
        """An agent takes, finishes or gives back a task. ``text`` is what
        came of it, or the files that it claims by taking it. Raises
        ToolError."""
        task = self.tasks.get(number)
        if not task or task.lead not in self.lists_of(name):
            raise ToolError(f"There is no task {number} on your lists.")
        work = {"take": self._take, "done": self._done, "free": self._give}
        if state not in work:
            raise ToolError("The state must be take, done or free.")
        return work[state](task, name, " ".join(text.split()))

    def _take(self, task: Task, name: str, files: str) -> str:
        if task.state == "done":
            raise ToolError(f"Task {task.id} is done already.")
        if task.agent not in ("", name):
            raise ToolError(f"{task.agent} has task {task.id}.")
        if busy := self._held_by(name, task):
            raise ToolError(f"Finish task {busy.id} first, or set it free.")
        files = files or task.files
        known = task.state == "taken" and files == task.files
        self._set(task, agent=name, state="taken", files=files)
        self.post.rooms.at_work(name)
        told = (
            f"You have task {task.id}: {task.text}\nDo it in this turn. If "
            "you stop before it is done, it is free again."
        )
        warning = "" if known else self._warn(self.tasks[task.id])
        return f"{told}\n{warning}" if warning else told

    def _warn(self, task: Task) -> str:
        """Tell an agent and its lead of others at work on the same files."""
        lines = []
        for number, same in clashes(task, list(self.tasks.values())).items():
            agent, files = self.tasks[number].agent, ", ".join(same)
            about = {"who": f"{agent} has", "files": files}
            lines.append(SAME_FILES.format(id=number, agent=agent, **about))
            if task.lead != task.agent:
                about |= {"name": task.agent, "id": task.id, "other": number}
                self.post.note_to(task.lead, TOLD_LEAD.format(**about))
        return "\n".join(lines)

    def _held_by(self, name: str, besides: Task) -> Task | None:
        return next(
            (
                t
                for t in self.tasks.values()
                if t.agent == name and t.state == "taken" and t.id != besides.id
            ),
            None,
        )

    def _done(self, task: Task, name: str, text: str) -> str:
        if task.state == "done":
            raise ToolError(f"Task {task.id} is done already.")
        if task.agent not in ("", name) and task.lead != name:
            raise ToolError(f"{task.agent} has task {task.id}.")
        result = text[:LONGEST_TASK]
        who = task.agent or name
        self._set(task, agent=who, state="done", result=result)
        if task.lead != name:
            said = f"Task {task.id} is done: {task.text}"
            said += f"\nWhat came of it: {result}" if result else ""
            self.post.send_note(name, [task.lead], said)
            self.post.rooms.task_done(name, self.tasks[task.id])
        left = self.of(task.lead, "free")
        if not left:
            return f"Task {task.id} is done. No other task is free."
        lines = "\n".join(self._line(t, name) for t in left[:LISTED])
        return (
            f"Task {task.id} is done. These are free, take the next one:\n"
            f"{lines}"
        )

    def _give(self, task: Task, name: str, _text: str) -> str:
        if task.state != "taken" or name not in (task.agent, task.lead):
            raise ToolError(f"You do not have task {task.id}.")
        self._free([task])
        self._tell()
        return f"Task {task.id} is free again."

    # --- what the user does --------------------------------------------------

    def set_for_user(self, number: int, state: str) -> None:
        if task := self.tasks.get(number):
            agent = task.agent if state == "done" else ""
            self._set(task, agent=agent, state=state)

    def remove(self, number: int) -> None:
        if self.tasks.pop(number, None):
            self._store.remove(number)
            self._tell()

    def start_work(self, lead: str) -> None:
        """Ask the agents of a lead for the user to take tasks."""
        has = {t.agent for t in self.of(lead, "taken")}
        idle = [n for n in self.post.tree.led_by(lead) if n not in has]
        free = self.of(lead, "free")
        text = (
            f"There are free tasks on the list of {lead}. Look at it with "
            "list_tasks, take one with set_task and do it. Go on until no "
            "task is free."
        )
        self.post.write_to(idle[: len(free)], text)

    # --- what frees a task ---------------------------------------------------

    def _set(self, task: Task, **values) -> None:
        task = replace(task, at=time.time(), **values)
        self.tasks[task.id] = task
        self.post._safely(self._store.change, task)
        self._tell()

    def _free(self, tasks: list[Task]) -> None:
        for task in tasks:
            task = replace(task, agent="", state="free")
            self.tasks[task.id] = task
            self.post._safely(self._store.change, task)

    def let_go(self, name: str) -> None:
        """An agent stopped before its work was done."""
        mine = [t for t in self.of_agent(name) if t.state == "taken"]
        if mine:
            self._free(mine)
            self._tell()

    def turn_over(self, name: str) -> None:
        """A turn ended well. Unless the agent waits for an answer, it does
        nothing more by itself, so what it did not finish is free again."""
        if not self.post.waits_for_answer(name):
            self.let_go(name)

    def move(self, old: str, new: str) -> None:
        """The work of an agent goes to another one, and its task with it."""
        for task in self.of_agent(old):
            if task.state == "taken" and task.lead in self.lists_of(new):
                self._set(task, agent=new)

    def of_agent(self, name: str) -> list[Task]:
        return [t for t in self.tasks.values() if t.agent == name]

    def check(self) -> None:
        """Agents that are closed or under another lead work on nothing
        here any more."""
        lost = [
            t
            for t in self.tasks.values()
            if t.state == "taken" and not self._still_has(t)
        ]
        if lost:
            self._free(lost)
            self._tell()

    def _still_has(self, task: Task) -> bool:
        member = self.post.member(task.agent)
        here = bool(member and member.driver)
        return here and task.lead in self.lists_of(member.name)

    def rename(self, old: str, new: str) -> None:
        self._store.rename(old, new)
        for number, t in self.tasks.items():
            lead = new if t.lead == old else t.lead
            agent = new if t.agent == old else t.agent
            self.tasks[number] = replace(t, lead=lead, agent=agent)
        self._tell()

    def forget(self, name: str) -> None:
        self._store.forget(name)
        self.load_kept()

    def load_kept(self) -> None:
        """Read the lists again, as they are."""
        found = self._store.tasks(self.post.project)
        self.tasks = {t.id: t for t in found}
        self._tell()
