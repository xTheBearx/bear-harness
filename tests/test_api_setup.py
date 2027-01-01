"""Keys, addresses, prices and the limit of API agents."""

import keyring
import pytest
from keyring.backends import fail

from bear_harness import api_keys, spending
from bear_harness.api_client import Call
from bear_harness.api_formats import ApiError
from bear_harness.api_keys import KeyProblem, find_key, save_key, store_problem
from bear_harness.api_prices import Usage, cost, listed
from bear_harness.api_service import ApiSetup, address, api_site
from bear_harness.sites import SiteError
from bear_harness.team import AgentProfile, load_team, save_team


def setup(provider="openai", url="https://ai.example/v1", model="m", **more):
    return ApiSetup(provider, url, model, **more)


@pytest.mark.parametrize(
    "provider, url, right",
    [
        ("openai", "https://ai.example", "https://ai.example/v1"),
        ("openai", " https://ai.example/api/v2/ ", "https://ai.example/api/v2"),
        ("openai", "http://localhost:8080", "http://localhost:8080/v1"),
        ("local", "http://[::1]:8080", "http://[::1]:8080/v1"),
        ("anthropic", "https://api.anthropic.com", "https://api.anthropic.com"),
    ],
)
def test_addresses_are_completed(provider, url, right):
    assert address(url, provider) == right


@pytest.mark.parametrize(
    "provider, url",
    [
        ("openai", ""),
        ("openai", "ai.example"),
        ("openai", "http://ai.example"),  # a key would travel in the open
        ("openai", "https://me:secret@ai.example"),
        ("openai", "https://ai.example/v1?key=secret"),
        ("openai", "https://ai.example:port"),
        ("local", "https://ai.example"),
        ("local", "http://localhost.example:80"),
    ],
)
def test_a_key_is_not_sent_just_anywhere(provider, url):
    with pytest.raises(SiteError):
        address(url, provider)


def test_a_key_belongs_to_one_address(key_store):
    assert save_key("ai.example", "secret") == ""
    assert key_store.keys == {("bear-harness", "ai.example"): "secret"}
    api_keys._held.clear()  # as after a start
    assert find_key(setup()) == "secret"
    with pytest.raises(KeyProblem, match=r"No key is saved for other\.example"):
        find_key(setup(url="https://other.example"))
    assert find_key(setup("local", "http://localhost:1")) == ""


def test_without_a_key_store_nothing_is_written(tmp_path):
    keyring.set_keyring(fail.Keyring())
    assert "no key store" in store_problem()
    assert "forgotten when Bear Harness closes" in save_key("ai.example", "s3")
    assert find_key(setup()) == "s3"  # until it closes
    assert not any(p.is_file() for p in tmp_path.rglob("*"))
    api_keys._held.clear()
    with pytest.raises(KeyProblem, match="No key is saved"):
        find_key(setup())


def test_a_store_that_writes_plain_files_is_not_used(key_store):
    key_store.priority = 0.5
    assert store_problem() and save_key("ai.example", "secret")
    assert not key_store.keys


def test_a_locked_store_is_told(key_store, monkeypatch):
    def locked(*_):
        raise keyring.errors.KeyringLocked

    monkeypatch.setattr(key_store, "get_password", locked)
    monkeypatch.setattr(key_store, "set_password", locked)
    with pytest.raises(KeyProblem, match="Unlock it and try again"):
        find_key(setup())
    assert "did not take the key" in save_key("ai.example", "secret")


def test_a_key_can_stay_in_a_variable(monkeypatch):
    one = setup(variable="MY_KEY")
    monkeypatch.delenv("MY_KEY", raising=False)
    with pytest.raises(KeyProblem, match="MY_KEY is not set"):
        find_key(one)
    monkeypatch.setenv("MY_KEY", "secret\n")
    assert find_key(one) == "secret"


def test_prices():
    sonnet = setup("anthropic", model="claude-sonnet-4-5-20250929")
    assert listed(sonnet)
    assert cost(sonnet, Usage(1_000_000, 100_000)) == pytest.approx(4.5)
    haiku = setup("anthropic", model="claude-haiku-5-5")
    assert cost(haiku, Usage(50_000, 0, 50_000)) == pytest.approx(0.0055)
    # One more token, and the whole request has the higher price.
    assert cost(haiku, Usage(50_001, 0, 50_000)) == pytest.approx(0.0275, 1e-3)
    new = setup("anthropic", model="claude-of-tomorrow")
    assert not listed(new) and cost(new, Usage(1, 1)) is None
    entered = setup(price_in=1.0, price_out=2.0)
    assert cost(entered, Usage(500_000, 500_000, 500_000)) == 2.0
    with pytest.raises(ValueError):
        setup(price_in=-1)


def test_there_is_no_limit_until_one_is_set():
    spending.spend("writer", 999, True)
    assert spending.spending().limit == 0 and not spending.spending_problem()
    spending.set_limit(5)
    assert "$5.00" in spending.spending_problem()
    spending.set_limit(0)
    assert not spending.spending_problem()


def test_a_new_day_starts_at_nothing(monkeypatch):
    spending.set_limit(3)
    spending.spend("writer", 1.5, True)
    spending.spend("reader", 1.6, False)
    now = spending.spending()
    assert str(now.total) == "about $3.10" and "$3.00" in now.problem
    spending.rename_spender("writer", "author")
    assert str(spending.spending().agents["author"]) == "$1.50"
    monkeypatch.setattr(spending, "_today", lambda: "2999-01-01")
    now = spending.spending()
    assert not now.agents and not now.problem and now.limit == 3


@pytest.mark.parametrize("text", ["{", "[]", '{"agents": 1}'])
def test_a_lost_limit_is_told_before_more_is_spent(text):
    spending.spending_file().parent.mkdir(parents=True)
    spending.spending_file().write_text(text)
    assert spending.spending().lost
    assert "could not be read" in spending.spending_problem()
    assert not spending.spending_problem()  # the user sent it again
    spending.spend("writer", 0.5, True)
    assert spending.spending().total.dollars == 0.5


def test_an_api_agent_is_kept_without_its_key():
    save_key("ai.example", "secret")
    one = setup(variable="MY_KEY", price_in=1.0, price_out=2.0)
    agent = AgentProfile("writer", api_site(one).name, "Writes", True, one)
    save_team([agent])
    team, problem = load_team()
    assert team == [agent] and not problem
    site = team[0].open_site()
    assert site.open_in == "api" and site.name == "m at ai.example"


async def test_models_are_read(api):
    found = await Call(setup("anthropic", api.url), "secret").models()
    assert [(m.name, m.output) for m in found] == [
        ("claude-sonnet-5-6", 32_000),
        ("claude-haiku-4-5", 8_000),
        ("house-model", 32_000),
    ]
    api.models = "nonsense"
    with pytest.raises(ApiError, match="not in the format chosen here"):
        await Call(setup("openai", api.url), "secret").models()
