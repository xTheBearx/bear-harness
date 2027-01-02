"""Send the requests of API agents and read what comes back."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

import httpx2

from .api_formats import (
    Answer,
    AnthropicFormat,
    ApiError,
    Model,
    OpenAIFormat,
    new_format,
    problem_text,
)
from .api_keys import hide
from .api_service import LOCAL, ApiSetup

# A model on this computer may first have to be loaded.
TIMEOUT = httpx2.Timeout(60, connect=15, read=600)
BUSY = (429, 500, 502, 503, 504, 529)
TRIES = 3
LONGEST_PAUSE = 30


class Call:
    """One request. Opening it raises ApiError unless it was accepted."""

    def __init__(self, setup: ApiSetup, key: str) -> None:
        self.setup = setup
        self.key = key
        self.format: AnthropicFormat | OpenAIFormat = new_format(setup)
        here = httpx2.URL(setup.url).host in LOCAL
        # A proxy cannot reach this computer.
        self._client = httpx2.AsyncClient(timeout=TIMEOUT, trust_env=not here)
        self._response: httpx2.Response | None = None

    async def models(self) -> list[Model]:
        """The models that the key may use. Asking for them costs nothing."""
        try:
            response = await self._once("GET", self.format.models_path)
            self._refuse(response)
            return self.format.models(response.json())
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ApiError(
                f"{self.setup.host} answers, but not in the format chosen here."
            ) from None
        finally:
            await self.close()

    async def open(self, history: list[dict], say) -> None:
        """Send the request. ``say`` is told when it has to be sent again."""
        body = self.format.body(self.setup, history)
        for left in reversed(range(TRIES)):
            response = await self._once("POST", self.format.path, body)
            if response.status_code not in BUSY or not left:
                break
            pause = self._pause(response, TRIES - left)
            if pause > LONGEST_PAUSE:
                break
            await response.aclose()
            host = self.setup.host
            say(f"{host} is busy, so this is sent again in {pause} s")
            await asyncio.sleep(pause)
        self._refuse(response)
        self._response = response

    async def _once(self, method: str, path: str, body=None):
        request = self._client.build_request(
            method,
            self.setup.url + path,
            headers=self.format.headers(self.key),
            json=body,
        )
        try:
            response = await self._client.send(request, stream=True)
            if not response.is_success or body is None:
                await response.aread()
            return response
        except httpx2.ConnectError as e:
            raise ApiError(self._unreachable()) from e
        except httpx2.HTTPError as e:
            raise ApiError(self._broken(e)) from e

    def _unreachable(self) -> str:
        host = self.setup.host
        if self.setup.local:
            return f"Nothing answers at {host}. Start Ollama or llama.cpp."
        return f"{host} cannot be reached. Check the address and the network."

    def _broken(self, error: Exception) -> str:
        return (
            f"The connection to {self.setup.host} broke off "
            f"({type(error).__name__}). Press Go on to ask again."
        )

    @staticmethod
    def _pause(response, tried: int) -> int:
        try:
            return max(1, int(response.headers.get("retry-after", "")))
        except ValueError:
            return 2**tried

    def _refuse(self, response) -> None:
        """Say why a request was turned down, if it was."""
        status, host = response.status_code, self.setup.host
        if response.is_success:
            return
        try:
            words = problem_text(response.json())
        except ValueError:
            words = problem_text(response.text)
        words = hide(words, self.key)
        reasons = {
            # Some providers repeat a part of the key here, so no quote.
            401: f"{host} refused the key. Enter another one for this agent.",
            402: f"{host} wants a payment first: {words}",
            403: f"This key may not do that at {host}.",
            404: f"{host} does not know this address or model: {words}",
            413: "This chat is too long for the provider. Start a new chat.",
            429: f"{host} has a limit that is reached now: {words}",
        }
        other = f"{host} did not accept the request ({status}): {words}"
        error = ApiError(reasons.get(status, other))
        error.status = status
        raise error

    async def _events(self) -> AsyncIterator[dict]:
        async for line in self._response.aiter_lines():
            data = line.removeprefix("data:").strip()
            if line.startswith("data:") and data != "[DONE]":
                yield json.loads(data)

    async def read(self) -> Answer:
        """Wait for the whole answer. What came before a problem is still in
        ``format.answer``, to be paid for."""
        try:
            async for event in self._events():
                self.format.take(event)
        except httpx2.HTTPError as e:
            raise ApiError(self._broken(e)) from e
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            raise ApiError(
                f"{self.setup.host} sent an answer that cannot be read."
            ) from e
        if not self.format.answer.done:
            raise ApiError(self._broken(EOFError()))
        return self.format.finish()

    async def close(self) -> None:
        if self._response:
            await self._response.aclose()
        await self._client.aclose()
