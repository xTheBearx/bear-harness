"""Set up outside agents that are played by a program of the tests."""

import json
import sys
from pathlib import Path

from .support import until

PROGRAM = Path(__file__).parents[1] / "fake_agents.py"
KINDS = {"claude": 0, "acp": 2, "codex": 1}


class Stage:
    """What the stand-in does, and what it heard."""

    def __init__(self, folder):
        self.folder = folder
        folder.mkdir()
        self.plays()

    def plays(self, *turns):
        text = json.dumps([list(turn) for turn in turns])
        (self.folder / "steps.json").write_text(text, encoding="utf-8")

    @property
    def heard(self):
        path = self.folder / "heard.jsonl"
        if not path.exists():
            return []
        lines = path.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines]

    def sign(self, name, on=True):
        path = self.folder / name
        path.touch() if on else path.unlink()


def command(kind):
    which = "claude" if kind == "claude" else "acp"
    return f'"{sys.executable}" "{PROGRAM}" {which}'


def open_form(w, kind):
    w.show_agents()
    w.agents.new_outside.click()
    form = w.outside_form
    form.kind.setCurrentIndex(KINDS[kind])
    form.command.setText(command(kind))
    return form


def check(form, state="ok"):
    form.check.click()
    until(lambda: form.state == state)


def add(w, name="builder", kind="claude", copy=False):
    form = open_form(w, kind)
    form.name.setText(name)
    form.copy.setChecked(copy)
    check(form)
    form.add.click()
    until(lambda: w.outside_form is None)
    until(lambda: w.assistant.send_button.isEnabled())
    return w._chat
