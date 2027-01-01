"""How Anthropic and the OpenAI format write requests and answers."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .api_prices import Usage
from .api_service import OUTPUT, ApiSetup
from .driver import BrowserError


class ApiError(BrowserError):
    """The provider did not answer, and what the user can do."""

    status = 0  # of the HTTP answer, if there was one


@dataclass(frozen=True)
class Model:
    name: str
    output: int = OUTPUT  # tokens of one answer at most


@dataclass
class Answer:
    """What came back for one request."""

    content: object = ""  # goes back to the provider as it is
    text: str = ""
    usage: Usage | None = None  # None if the provider did not count
    cut: bool = False  # the answer is longer than allowed
    done: bool = False
    heard: int = 0  # characters received, also of what is not shown


def problem_text(data: object) -> str:
    """The provider's own words for a problem. Both formats put them in the
    same place, and some servers only send text."""
    error = data.get("error", data) if isinstance(data, dict) else data
    if isinstance(error, dict):
        error = error.get("message", "")
    return " ".join(str(error).split())[:300]


def _number(value: object) -> int:
    return value if isinstance(value, int) and value > 0 else 0


class AnthropicFormat:
    """The Messages API, in its version of 21 October 2026."""

    models_path = "/v1/models?limit=1000"
    path = "/v1/messages"

    def __init__(self) -> None:
        self.answer = Answer(usage=Usage(sure=False))
        self._blocks: dict[int, dict] = {}
        self._counts: dict[str, object] = {}

    @staticmethod
    def headers(key: str) -> dict[str, str]:
        return {"x-api-key": key, "anthropic-version": "2026-10-21"}

    @staticmethod
    def models(data: dict) -> list[Model]:
        return [
            Model(
                one["id"], min(_number(one.get("max_tokens", OUTPUT)), OUTPUT)
            )
            for one in data["data"]
        ]

    @staticmethod
    def body(setup: ApiSetup, history: list[dict]) -> dict:
        return {
            "model": setup.model,
            "max_tokens": setup.output,
            "stream": True,
            # What was said before is then read at a small part of the price.
            "cache_control": {"type": "ephemeral"},
            "messages": history,
        }

    def take(self, event: dict) -> None:
        """Add the next piece of the answer."""
        kind = event.get("type")
        if kind == "message_start":
            self._count(event["message"].get("usage"))
        elif kind == "content_block_start":
            self._blocks[event["index"]] = dict(event["content_block"])
        elif kind == "content_block_delta":
            self._grow(self._blocks[event["index"]], event["delta"])
        elif kind == "message_delta":
            self._count(event.get("usage"))
            self._stopped(event["delta"])
        elif kind == "message_stop":
            self.answer.done = self.answer.usage.sure = True
        elif kind == "error":
            raise ApiError(f"Anthropic stopped: {problem_text(event)}")

    def _grow(self, block: dict, delta: dict) -> None:
        for key in ("text", "thinking", "signature"):
            if delta.get("type") == f"{key}_delta":
                block[key] = block.get(key, "") + delta[key]
                self.answer.heard += len(delta[key])

    def _count(self, usage: dict | None) -> None:
        # The later figures are totals, not additions.
        self._counts |= {k: v for k, v in (usage or {}).items() if v}
        seen = self.answer.usage
        seen.fresh = _number(self._counts.get("input_tokens"))
        seen.answered = _number(self._counts.get("output_tokens"))
        seen.cached = _number(self._counts.get("cache_read_input_tokens"))
        seen.written = _number(self._counts.get("cache_creation_input_tokens"))

    def _stopped(self, delta: dict) -> None:
        why = delta.get("stop_reason")
        if why == "refusal":
            about = (delta.get("stop_details") or {}).get("category")
            raise ApiError(
                "The model declined to answer this"
                f"{f' ({about})' if about else ''}. Ask for it in another way, "
                "or start a new chat."
            )
        self.answer.cut = why in ("max_tokens", "model_context_window_exceeded")

    def finish(self) -> Answer:
        # An empty text is refused when it comes back.
        blocks = [
            b
            for _, b in sorted(self._blocks.items())
            if b.get("type") != "text" or b.get("text")
        ]
        self.answer.content = blocks
        self.answer.text = "".join(
            b["text"] for b in blocks if b.get("type") == "text"
        )
        return self.answer


class OpenAIFormat:
    """Chat completions, as OpenAI, Ollama, llama.cpp and others have them."""

    models_path = "/models"
    path = "/chat/completions"

    def __init__(self) -> None:
        self.answer = Answer()
        self._parts: list[str] = []

    @staticmethod
    def headers(key: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {key}"} if key else {}

    @staticmethod
    def models(data: dict) -> list[Model]:
        return [Model(one["id"]) for one in data.get("data") or []]

    @staticmethod
    def body(setup: ApiSetup, history: list[dict]) -> dict:
        return {
            "model": setup.model,
            "stream": True,
            "stream_options": {"include_usage": True},
            "messages": history,
        }

    def take(self, event: dict) -> None:
        if event.get("error"):
            raise ApiError(f"The provider stopped: {problem_text(event)}")
        if usage := event.get("usage"):
            self._count(usage)
        for choice in event.get("choices") or []:
            delta = choice.get("delta") or {}
            self._parts.append(delta.get("content") or "")
            thought = delta.get("reasoning_content") or delta.get("reasoning")
            self.answer.heard += len(self._parts[-1]) + len(str(thought or ""))
            if refusal := delta.get("refusal"):
                self._parts.append(refusal)
            self._stopped(choice.get("finish_reason"))

    def _count(self, usage: dict) -> None:
        read = _number(usage.get("prompt_tokens"))
        details = usage.get("prompt_tokens_details") or {}
        cached = min(_number(details.get("cached_tokens")), read)
        answered = _number(usage.get("completion_tokens"))
        self.answer.usage = Usage(read - cached, answered, cached)

    def _stopped(self, why: str | None) -> None:
        if why == "content_filter":
            raise ApiError(
                "The provider's filter stopped this answer. Ask for it in "
                "another way, or start a new chat."
            )
        self.answer.done |= bool(why)
        self.answer.cut |= why == "length"

    def finish(self) -> Answer:
        # Some local models write their thoughts first. They are no answer,
        # and a tool call in them is not meant.
        text = "".join(self._parts)
        text = re.sub(r"\A\s*<think>.*?(</think>\s*|\Z)", "", text, flags=re.S)
        self.answer.content = self.answer.text = text
        return self.answer


def new_format(setup: ApiSetup) -> AnthropicFormat | OpenAIFormat:
    """Reads one answer. Make another for the next."""
    return (
        AnthropicFormat() if setup.provider == "anthropic" else OpenAIFormat()
    )
