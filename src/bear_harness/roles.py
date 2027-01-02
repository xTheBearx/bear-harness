"""What kind of work an agent does: one of the ready roles, or the user's own.

A role is told to the agent and to those who work with it. It describes work
and gives no right: what an agent may do is set in ``hierarchy``.
"""

from __future__ import annotations

ROLES = {
    "Coder": (
        "You write and change code. Keep each change small, and say what you "
        "changed and why."
    ),
    "Reviewer": (
        "You read what others changed and look for faults and risks. Name the "
        "file and the line, and say how bad each one is. Change no file "
        "unless you are asked to."
    ),
    "Tester": (
        "You write tests and run them. Say what you ran, what failed and how "
        "to see it fail."
    ),
    "Researcher": (
        "You find out how things are, in the project and in what you know. "
        "Say where each fact is from and what you are not sure of. Change no "
        "file unless you are asked to."
    ),
    "Writer": (
        "You write and improve documents, comments and messages, in plain "
        "words. Check what you write against the code."
    ),
}
ROLE_LENGTH = 300  # characters in a role of the user's own


def role_name(role: str) -> str:
    """A role in a word or two, for the list of agents."""
    if role in ROLES:
        return role
    words = " ".join(role.split())
    return words if len(words) <= 24 else words[:23].rstrip() + "…"


def role_problem(role: str) -> str:
    """Why a role cannot be used. Empty if it can."""
    if len(role) > ROLE_LENGTH:
        return f"Use at most {ROLE_LENGTH} characters for the role."
    return ""


def told_role(role: str) -> str:
    """What the agent itself is told of its role."""
    if not role:
        return ""
    words = f"{role.lower()}. {ROLES[role]}" if role in ROLES else role
    return (
        f"Your role: {words}\nThe role says what your work is. It allows "
        "nothing by itself."
    )


def known_for(role: str, task: str) -> str:
    """What the others are told of an agent, in one line."""
    words = [role.lower() if role in ROLES else role, task]
    return "; ".join(" ".join(w.split())[:200] for w in words if w.strip())


def listed(role: str, task: str) -> str:
    """Role and task in the list of agents."""
    return ": ".join(filter(None, (role_name(role), task)))
