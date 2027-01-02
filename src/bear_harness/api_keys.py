"""The keys of API agents: in the key store of the system, never in a file.

Each key is saved for one address and is sent nowhere else.
"""

from __future__ import annotations

import os

import keyring

from .api_service import ApiSetup
from .driver import BrowserError

SERVICE = "bear-harness"
NO_STORE = (
    "This computer has no key store that Bear Harness can use. A key you "
    "enter is forgotten when Bear Harness closes. To keep one, put it in an "
    "environment variable and choose “From a variable”."
)
_held: dict[str, str] = {}  # address -> key, until the program ends


class KeyProblem(BrowserError):
    """There is no key to use, and why."""


def store_problem() -> str:
    """Why no key can be saved here. Empty if the system has a key store."""
    try:
        # Lower ones are no store at all, or write keys to a plain file.
        usable = keyring.get_keyring().priority >= 1
    except Exception:  # a store can fail in its own ways while it starts
        usable = False
    return "" if usable else NO_STORE


def save_key(host: str, key: str) -> str:
    """Keep a key for an address. Returns what to tell the user if it could
    not be saved for the next start."""
    _held[host] = key
    if problem := store_problem():
        return problem
    try:
        keyring.set_password(SERVICE, host, key)
    except Exception as e:
        return (
            f"The key store did not take the key ({type(e).__name__}). It is "
            "forgotten when Bear Harness closes."
        )
    return ""


def find_key(setup: ApiSetup) -> str:
    """The key to send. Raises KeyProblem if there is none."""
    if setup.local:
        return ""
    if name := setup.variable:
        if key := os.environ.get(name, "").strip():
            return key
        raise KeyProblem(
            f"The variable {name} is not set. Set it and start Bear Harness "
            "again, or save a key for this agent."
        )
    if key := _held.get(setup.host) or _stored(setup.host):
        _held[setup.host] = key
        return key
    raise KeyProblem(f"No key is saved for {setup.host}. Enter one first.")


def _stored(host: str) -> str:
    if store_problem():
        return ""
    try:
        return keyring.get_password(SERVICE, host) or ""
    except Exception as e:
        raise KeyProblem(
            f"The key store could not be read ({type(e).__name__}). Unlock "
            "it and try again."
        ) from e


def key_place(setup: ApiSetup) -> str:
    """Where the key of an agent is, in a few words."""
    if setup.local:
        return "None needed"
    return f"In {setup.variable}" if setup.variable else "In the key store"


def hide(text: str, key: str) -> str:
    """Take a key out of what a server says."""
    return text.replace(key, "<key>") if key else text
