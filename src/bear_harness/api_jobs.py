"""What the window asks of providers and the key store, in the background."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, Signal

from .api_client import Call
from .api_formats import ApiError, Model
from .api_keys import KeyProblem, find_key, save_key, store_problem
from .api_service import ApiSetup
from .latest import Latest


@dataclass
class Check:
    """What came of trying an address and its key."""

    ok: bool
    text: str
    models: list[Model] = field(default_factory=list)


class ApiJobs(QObject):
    """Answers come back as signals, as the key store may ask the user."""

    store = Signal(str)  # why there is no key store, or ""
    checked = Signal(object, object)  # the ApiSetup and a Check
    kept = Signal(str)  # a key is in place; what to tell the user, or ""

    def __init__(self, backend) -> None:
        super().__init__()
        self.backend = backend
        self._latest = Latest(backend)
        self.stop = self._latest.stop  # nobody waits for the check any more

    def look_for_store(self) -> None:
        async def work() -> None:
            self.store.emit(await asyncio.to_thread(store_problem))

        self.backend.submit(work())

    def check(self, setup: ApiSetup, typed: str) -> None:
        """Ask for the models, with a key that is not saved yet."""
        self._latest.start(
            self._check(setup, typed),
            lambda found: self.checked.emit(setup, found),
        )

    async def _check(self, setup: ApiSetup, typed: str) -> Check:
        try:
            key = typed or await asyncio.to_thread(find_key, setup)
            models = await Call(setup, key).models()
        except KeyProblem as e:
            return Check(False, str(e))
        except ApiError as e:
            if e.status in (404, 405) and setup.provider != "anthropic":
                text = (
                    f"{setup.host} answers, but does not list its models. "
                    "Enter the name of one."
                )
                return Check(True, text)
            return Check(False, str(e))
        return self._found(setup, models)

    @staticmethod
    def _found(setup: ApiSetup, models: list[Model]) -> Check:
        if not models:
            text = f"{setup.host} answers, but has no model yet."
            return Check(False, text)
        what = "The address answers" if setup.local else "The key works"
        return Check(True, f"{what}. Nothing was charged.", models)

    def keep(self, host: str, key: str) -> None:
        async def work() -> None:
            self.kept.emit(await asyncio.to_thread(save_key, host, key))

        self.backend.submit(work())
