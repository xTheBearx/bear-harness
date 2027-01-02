"""Work on the backend's thread of which only the newest counts."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine


class Latest:
    """Starting again, or stopping, ends the work before. Then nobody hears
    of it."""

    def __init__(self, backend) -> None:
        self.backend = backend
        self._work: asyncio.Task | None = None  # only for the backend thread

    def start(self, work: Coroutine, done: Callable) -> None:
        """``done`` gets the result, on the backend's thread."""
        self.backend.submit(self._run(work, done))

    def stop(self) -> None:
        self.backend.submit(self._cancel())

    async def _run(self, work: Coroutine, done: Callable) -> None:
        await self._cancel()
        mine = self._work = asyncio.create_task(work)
        await asyncio.wait({mine})
        if not mine.cancelled():
            done(mine.result())

    async def _cancel(self) -> None:
        if self._work:
            self._work.cancel()
            await asyncio.wait({self._work})
