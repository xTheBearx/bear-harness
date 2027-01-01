"""The limits for messages between agents, and whether chats are saved."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass

from .hierarchy import Always
from .record import note
from .sites import home

KEPT_DAYS = 30


@dataclass
class Rules:
    """What the user can change under Rules in the Agents view."""

    in_a_row: int = 12  # messages between two agents without the user
    a_minute: int = 6  # messages that one agent may send
    patience: int = 10  # minutes until a sender is told of no answer
    save: bool = True  # keep messages and conversations for KEPT_DAYS
    # What comes to the user even under a lead that may approve.
    ask_git: bool = True
    ask_secret: bool = True
    ask_outside: bool = True

    def __post_init__(self) -> None:
        # 0 stands for no limit.
        for name in ("in_a_row", "a_minute", "patience"):
            setattr(self, name, max(0, int(getattr(self, name))))
        self.save = bool(self.save)
        for name in ("ask_git", "ask_secret", "ask_outside"):
            # Only a plain false lets a lead decide this.
            setattr(self, name, getattr(self, name) is not False)

    @property
    def always(self) -> Always:
        return Always(self.ask_git, self.ask_secret, self.ask_outside)


def load_rules() -> tuple[Rules, str]:
    """The rules, and what to tell the user if they cannot be read."""
    path = home() / "rules.json"
    try:
        return Rules(**json.loads(path.read_text(encoding="utf-8"))), ""
    except FileNotFoundError:
        return Rules(), ""
    except (OSError, ValueError, TypeError) as e:
        note("error", f"The rules are unreadable: {type(e).__name__}")
        # Saving may have been switched off, so nothing is written for now.
        return Rules(save=False), (
            "The rules for all agents could not be read, so the usual ones "
            "count and nothing is saved. Set them again under Rules in the "
            "Agents view."
        )


def save_rules(rules: Rules) -> None:
    """Raises OSError."""
    path = home() / "rules.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_suffix(".new")
    draft.write_text(json.dumps(asdict(rules), indent=2), encoding="utf-8")
    os.replace(draft, path)
