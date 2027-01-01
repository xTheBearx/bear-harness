"""The conversation of an API agent.

It sends and waits like the chat on a website, so the agent loop, the tools
and the approvals are the same. The provider keeps nothing: the whole
conversation goes along with every request.
"""

from __future__ import annotations

import asyncio

from .api_client import Call
from .api_formats import Answer, ApiError
from .api_keys import find_key
from .api_prices import Usage, cost
from .chat import Reply
from .paste import PasteChat, PasteDriver
from .spending import spend, spending_problem

# For an answer that stopped before the provider counted it.
LETTERS = 4  # in a token, about


class ApiDriver(PasteDriver):
    """Stands for the page that an API agent does not have."""

    owner = None  # the AgentProfile that spends


class ApiChat(PasteChat):
    def __init__(self, site, driver: ApiDriver, ui) -> None:
        super().__init__(site, driver, ui)
        self.history: list[dict] = []
        self._open: Call | None = None
        self._before: str | None = None  # what the next message was added to
        self._last = ""  # the text of the last answer

    async def sketch(self) -> str:
        return "An API agent has no page."

    async def send(self, text: str) -> None:
        """Hand over a message. Returns once the provider has accepted it."""
        last = self.history[-1] if self.history else None
        if last and last["role"] == "user":  # it was never answered
            self._before = last["content"]
            last["content"] += f"\n\n{text}"
        else:
            self._before = None
            self.history.append({"role": "user", "content": text})
        self.note(f"message of {len(text)} characters", text)
        await self._ask()

    def take_back(self) -> None:
        """Forget the last message, which goes back to the user."""
        if self._before is None:
            self.history.pop()
        else:
            self.history[-1]["content"] = self._before

    async def _ask(self) -> None:
        setup = self.site.setup
        if not setup.local and (problem := self._limit_problem()):
            raise ApiError(problem)
        key = await asyncio.to_thread(find_key, setup)
        call = Call(setup, key)
        try:
            await call.open(self.history, self._say_again)
        except BaseException:
            await call.close()
            raise
        self._open = call

    @staticmethod
    def _limit_problem() -> str:
        try:
            return spending_problem()
        except OSError as e:
            return f"The cost could not be saved: {e}"

    def _say_again(self, text: str) -> None:
        self.ui.activity(text, "")

    async def wait_reply(self) -> Reply:
        if not self._open:
            if not self.history:
                raise ApiError("Nothing was asked in this chat yet.")
            if self.history[-1]["role"] == "assistant":
                return Reply(self._last, [])
            await self._ask()
        call, self._open = self._open, None
        try:
            answer = await call.read()
        finally:
            try:
                self._pay(call.format.answer)
            finally:
                await call.close()
        self.note(f"answer of {len(answer.text)} characters", answer.text)
        if answer.cut:
            self.ui.activity("The answer was cut off at its longest size", "")
        if answer.content:
            self.history.append(
                {"role": "assistant", "content": answer.content}
            )
        self._last = answer.text
        return Reply(answer.text, [])

    def _pay(self, answer: Answer) -> None:
        """Count what a request cost, also if it was stopped."""
        usage = answer.usage or Usage(sure=False)
        if not usage.sure:
            if not answer.usage:
                usage.fresh = len(str(self.history)) // LETTERS
            heard = answer.heard // LETTERS
            usage.answered = max(usage.answered, heard)
        setup = self.site.setup
        try:
            spend(self.driver.owner.name, cost(setup, usage), usage.sure)
        except OSError as e:
            raise ApiError(f"The cost could not be saved: {e}") from e
        self.note(
            f"{usage.fresh} tokens read, {usage.cached} from the cache, "
            f"{usage.answered} answered"
        )
        self.ui.spent()

    async def later(self) -> None:
        """Nothing comes without being asked for."""

    def accept_current(self) -> None:
        pass

    def take(self, text: str) -> None:
        pass
