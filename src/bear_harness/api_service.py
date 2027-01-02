"""Where an API agent gets its answers: the provider, address and model."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from .sites import Site, SiteError

ANTHROPIC = "https://api.anthropic.com"
PROVIDERS = {
    "anthropic": "Anthropic",
    "openai": "An address with the OpenAI format",
    "local": "This computer: Ollama, llama.cpp",
}
ADDRESSES = {
    "anthropic": ANTHROPIC,
    "openai": "https://api.openai.com/v1",
    "local": "http://localhost:11434/v1",
}
VARIABLES = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}
LOCAL = ("localhost", "127.0.0.1", "::1")
# The longest message in characters. A model on this computer often has room
# for only a few pages.
LONGEST = {"anthropic": 60_000, "openai": 60_000, "local": 12_000}
OUTPUT = 32_000  # tokens of one answer, where the provider wants a limit


@dataclass
class ApiSetup:
    """What is saved of an API agent. The key itself is never part of it."""

    provider: str
    url: str
    model: str = ""
    variable: str = ""  # holds the key; empty if it is in the key store
    price_in: float | None = None  # dollars for a million tokens, if the
    price_out: float | None = None  # user entered them
    output: int = OUTPUT  # tokens of one answer at most

    def __post_init__(self) -> None:
        if self.provider not in PROVIDERS:
            raise ValueError(f"There is no provider named {self.provider!r}.")
        self.url = address(self.url, self.provider)
        for price in (self.price_in, self.price_out):
            if price is not None and not 0 <= float(price) < 1e6:
                raise ValueError("A price has to be 0 or more.")

    @property
    def host(self) -> str:
        """The address without its path. A key belongs to one of these."""
        return urlsplit(self.url).netloc.lower()

    @property
    def local(self) -> bool:
        return self.provider == "local"

    @property
    def label(self) -> str:
        # A website's name has no spaces, so this is never one of those.
        return f"{self.model} at {self.host}"


def address(url: str, provider: str) -> str:
    """A complete address. Raises SiteError if a key must not go there."""
    url = url.strip().rstrip("/")
    try:
        parts = urlsplit(url)
        here, _ = parts.hostname in LOCAL, parts.port
    except ValueError:
        raise SiteError("This is not an address.") from None
    if provider == "local" and not here:
        raise SiteError(
            "This computer is http://localhost with a port. For another "
            "computer, choose the OpenAI format."
        )
    schemes = ("https", "http") if here else ("https",)
    if not parts.hostname or parts.scheme not in schemes:
        raise SiteError("The address must start with https://")
    if any((parts.username, parts.password, parts.query, parts.fragment)):
        raise SiteError("Enter the address alone, without a key in it.")
    bare = provider != "anthropic" and not parts.path
    return f"{url}/v1" if bare else url


def variable_problem(name: str) -> str:
    """Why an environment variable cannot have this name. Empty if it can."""
    if re.fullmatch(r"[A-Za-z_]\w*", name, re.ASCII):
        return ""
    return "Enter the name of the variable, not the key."


@dataclass
class ApiSite(Site):
    """Stands where a website does, so an API agent works like the others."""

    setup: ApiSetup | None = None

    def __post_init__(self) -> None:
        self.hosts = [self.setup.host]

    def save(self) -> None:
        """Nothing. What an API agent needs is saved with the agent."""


def api_site(setup: ApiSetup) -> ApiSite:
    return ApiSite(
        setup.label,
        setup.url,
        submit="auto",
        max_chars=LONGEST[setup.provider],
        open_in="api",
        setup=setup,
    )
