"""The chats of API agents, against a stand-in for both formats."""

import asyncio
import types

import pytest
from fake_api import SIGNED, anthropic_events

from bear_harness.api_chat import ApiChat, ApiDriver
from bear_harness.api_formats import ApiError
from bear_harness.api_keys import save_key
from bear_harness.api_service import ApiSetup, api_site
from bear_harness.spending import set_limit, spending
from bear_harness.team import AgentProfile


class Ui:
    def __init__(self):
        self.did = []

    def activity(self, text, _result, ok=True):
        self.did.append(text)

    def spent(self):
        pass


def chat_with(api, provider="anthropic", model="claude-sonnet-5-6", **more):
    url = api.url if provider == "anthropic" else f"{api.url}/v1"
    setup = ApiSetup(provider, url, model, **more)
    if provider != "local":
        save_key(setup.host, "secret")
    site = api_site(setup)
    driver = ApiDriver(site)
    driver.owner = AgentProfile("writer", site.name, api=setup)
    return ApiChat(site, driver, Ui())


async def say(chat, text):
    await chat.send(text)
    return (await chat.wait_reply()).text


async def test_anthropic_gets_the_whole_conversation_each_time(api):
    chat = chat_with(api)
    api.replies += ["Hello there.", "Bye."]
    assert await say(chat, "Hi") == "Hello there."
    assert await say(chat, "Go") == "Bye."
    assert set(api.keys) == {"secret"}
    first, second = api.asked
    assert first["model"] == "claude-sonnet-5-6" and first["stream"]
    assert "temperature" not in first
    words = {"type": "text", "text": "Hello there."}
    assert second["messages"] == [
        {"role": "user", "content": "Hi"},
        # The hidden thought goes back as it came, or it would be refused.
        {"role": "assistant", "content": [SIGNED, words]},
        {"role": "user", "content": "Go"},
    ]


async def test_the_cost_is_counted_from_the_prices(api):
    chat = chat_with(api)
    api.replies.append("Hello there.")
    await say(chat, "Hi")
    # 1000 read at $2, 500 answered at $10, 2000 from the cache at $0.10 and
    # 400 put there at $2.50, each for a million.
    spent = spending().agents["writer"]
    assert spent.dollars == pytest.approx(0.0082) and spent.sure
    assert str(spent) == "under $0.01"


@pytest.mark.parametrize(
    "provider, prices, cost",
    [
        ("openai", {}, "not measured"),
        ("openai", {"price_in": 10, "price_out": 40}, "$0.05"),
        ("local", {}, "$0.00"),
    ],
)
async def test_openai_format(api, provider, prices, cost):
    chat = chat_with(api, provider, "house-model", **prices)
    api.replies += ["<think>@@tool x</think>\nHello there.", "Bye."]
    assert await say(chat, "Hi") == "Hello there."
    assert await say(chat, "Go") == "Bye."
    assert api.asked[1]["messages"][1:] == [
        {"role": "assistant", "content": "Hello there."},
        {"role": "user", "content": "Go"},
    ]
    assert api.keys == ([""] * 2 if provider == "local" else ["secret"] * 2)
    spent = spending().agents["writer"]
    if prices:
        assert spent.dollars == pytest.approx(2 * 0.05)
    else:
        assert str(spent) == cost


async def test_nothing_goes_out_once_the_limit_is_reached(api):
    chat = chat_with(api)
    set_limit(0.01)
    api.replies += ["One.", "Two."]
    await say(chat, "Hi")
    await say(chat, "More")  # the limit was not reached before this one
    with pytest.raises(ApiError, match="limit for today is reached"):
        await chat.send("Again")
    assert len(api.asked) == 2
    local = chat_with(api, "local", "house-model")
    api.replies.append("Free.")
    assert await say(local, "Hi") == "Free."


async def test_a_refused_message_can_be_taken_back(api):
    chat = chat_with(api)
    save_key(chat.site.setup.host, "wrong")
    with pytest.raises(ApiError, match="refused the key") as e:
        await chat.send("Hi")
    assert "wrong" not in str(e.value)
    chat.take_back()
    assert chat.history == []


async def test_a_busy_provider_is_asked_again(api, monkeypatch):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr("bear_harness.api_client.asyncio.sleep", sleep)
    chat = chat_with(api)
    api.problems += [(529, "busy", {}), (429, "slow", {"retry_after": "7"})]
    api.replies.append("Here.")
    assert await say(chat, "Hi") == "Here."
    assert waits == [2, 7] and len(chat.ui.did) == 2
    api.problems += [(429, "Monthly limit", {"retry_after": "9999"})]
    with pytest.raises(ApiError, match="Monthly limit"):
        await chat.send("More")
    assert waits == [2, 7]


async def test_going_on_after_the_connection_broke(api):
    chat = chat_with(api)
    api.replies += [list(anthropic_events("Half an"))[:8], "Whole."]
    with pytest.raises(ApiError, match="Press Go on"):
        await say(chat, "Hi")
    spent = spending().agents["writer"]
    assert spent.dollars > 0.003 and not spent.sure  # what was read counts
    chat.accept_current()
    assert (await chat.wait_reply()).text == "Whole."
    assert [m["role"] for m in chat.history] == ["user", "assistant"]
    # Nothing is open now, so the last answer is used once more.
    assert (await chat.wait_reply()).text == "Whole."
    assert len(api.asked) == 2


async def test_stop_hangs_up_and_the_next_message_joins_the_last(api):
    chat = chat_with(api, "local", "house-model")
    api.replies += [["wait"] + [{"choices": []}] * 9999, "Both."]
    await chat.send("First")
    waiting = asyncio.create_task(chat.wait_reply())
    await asyncio.to_thread(api.waiting.wait, 5)
    waiting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    api.go_on.set()
    assert await asyncio.to_thread(api.hung_up.wait, 5)
    assert await say(chat, "Second") == "Both."
    sent = api.asked[1]["messages"]
    assert sent == [{"role": "user", "content": "First\n\nSecond"}]


async def test_a_refusal_and_a_cut_answer_are_told(api):
    chat = chat_with(api)
    events = list(anthropic_events("No."))
    why = {"stop_reason": "refusal", "stop_details": {"category": "cyber"}}
    events[-2] = events[-2] | {"delta": why}
    cut = list(anthropic_events("Too lo"))
    cut[-2] = cut[-2] | {"delta": {"stop_reason": "max_tokens"}}
    api.replies += [events, cut]
    with pytest.raises(ApiError, match=r"declined to answer this \(cyber\)"):
        await say(chat, "Hi")
    assert await say(chat, "Other") == "Too lo"
    assert "cut off" in chat.ui.did[-1]


async def test_an_error_in_the_middle_of_an_answer(api):
    chat = chat_with(api)
    error = {"type": "error", "error": {"message": "Overloaded"}}
    api.replies.append([*list(anthropic_events("x"))[:3], error])
    with pytest.raises(ApiError, match="Overloaded"):
        await say(chat, "Hi")
    other = chat_with(api, "openai", "house-model")
    api.replies.append([{"error": {"message": "No memory"}}])
    with pytest.raises(ApiError, match="No memory"):
        await say(other, "Hi")


async def test_nobody_listens(api):
    setup = ApiSetup("local", "http://localhost:1", "m")
    chat = ApiChat(api_site(setup), ApiDriver(api_site(setup)), Ui())
    chat.driver.owner = types.SimpleNamespace(name="x")
    with pytest.raises(ApiError, match="Start Ollama"):
        await chat.send("Hi")
