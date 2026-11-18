"""The transport: discovery, the retry policy and one request, all without a network.

What a reply means is pinned in ``test_registryread``; this is the client around it.
"""

from __future__ import annotations

import re

import pytest

from tfschema.eligibility import RegistryError
from tfschema.registry import (
    DISCOVERY_PATH,
    PROVIDERS_SERVICE,
    HttpRegistry,
    build_request,
    fetch_json,
)
from tfschema.scope import DEFAULT_HOST


class _Transport:
    """A fake transport that fails a given number of times before answering."""

    def __init__(self, failures: list[RegistryError], answer: object) -> None:
        self.failures = failures
        self.answer = answer
        self.urls: list[str] = []

    @property
    def calls(self) -> int:
        return len(self.urls)

    def __call__(self, url: str) -> object:
        self.urls.append(url)
        if self.failures:
            raise self.failures.pop(0)
        return self.answer


def test_a_rate_limit_is_retried_with_backoff() -> None:
    transport = _Transport(
        [RegistryError("429", retryable=True), RegistryError("503", retryable=True)],
        {"versions": [{"version": "1.0.0"}]},
    )
    slept: list[float] = []
    registry = HttpRegistry(DEFAULT_HOST, fetch=transport, sleep=slept.append)

    versions = registry.available_versions("hashicorp/tls")

    assert [str(entry.version) for entry in versions] == ["1.0.0"]
    assert transport.calls == 3
    assert slept == [1.0, 2.0]
    assert transport.urls == [f"https://{DEFAULT_HOST}/v1/providers/hashicorp/tls/versions"] * 3


def test_a_client_error_is_not_retried() -> None:
    transport = _Transport([RegistryError("404", retryable=False)], {})
    registry = HttpRegistry(DEFAULT_HOST, fetch=transport, sleep=lambda _: None)

    with pytest.raises(RegistryError, match="404"):
        registry.available_versions("hashicorp/tls")
    assert transport.calls == 1


def test_retries_are_bounded() -> None:
    failures = [RegistryError("503", retryable=True) for _ in range(10)]
    transport = _Transport(failures, {})
    registry = HttpRegistry(DEFAULT_HOST, fetch=transport, sleep=lambda _: None, attempts=3)

    with pytest.raises(RegistryError, match="503"):
        registry.available_versions("hashicorp/tls")
    assert transport.calls == 3


def test_a_non_https_url_is_refused() -> None:
    """The registry host comes from the manifest, so the scheme is checked, not assumed."""
    with pytest.raises(RegistryError, match="non-HTTPS"):
        fetch_json("file:///etc/passwd", timeout=1.0)


class _Private:
    """A private registry: a discovery document, then the versions it points at."""

    def __init__(self, base: str, *, service: str = PROVIDERS_SERVICE) -> None:
        self.base = base
        self.service = service
        self.urls: list[str] = []

    def __call__(self, url: str) -> object:
        self.urls.append(url)
        if url.endswith(DISCOVERY_PATH):
            return {self.service: self.base, "modules.v1": "/api/v1/modules/"}
        return {"versions": [{"version": "1.2.3"}]}


def test_a_private_registry_is_discovered_rather_than_assumed() -> None:
    """The protocol says the base URL comes from discovery, and products differ."""
    transport = _Private("/api/v2/providers/")
    registry = HttpRegistry("registry.example.com", fetch=transport, sleep=lambda _: None)

    versions = registry.available_versions("acme/thing")

    assert [str(entry.version) for entry in versions] == ["1.2.3"]
    assert transport.urls == [
        f"https://registry.example.com{DISCOVERY_PATH}",
        "https://registry.example.com/api/v2/providers/acme/thing/versions",
    ]


def test_discovery_happens_once_per_client() -> None:
    transport = _Private("/api/v2/providers/")
    registry = HttpRegistry("registry.example.com", fetch=transport, sleep=lambda _: None)

    registry.available_versions("acme/thing")
    registry.available_versions("acme/other")

    assert transport.urls.count(f"https://registry.example.com{DISCOVERY_PATH}") == 1


def test_an_absolute_base_url_is_honored() -> None:
    """Discovery may answer with a different host entirely, and does in the wild."""
    transport = _Private("https://releases.example.com/providers/")
    registry = HttpRegistry("registry.example.com", fetch=transport, sleep=lambda _: None)

    registry.available_versions("acme/thing")

    assert transport.urls[-1] == "https://releases.example.com/providers/acme/thing/versions"


def test_a_base_without_a_trailing_slash_does_not_lose_a_path_segment() -> None:
    """Resolving a relative path against ``/api/v2`` would throw the ``v2`` away."""
    transport = _Private("/api/v2")
    registry = HttpRegistry("registry.example.com", fetch=transport, sleep=lambda _: None)

    registry.available_versions("acme/thing")

    assert transport.urls[-1] == "https://registry.example.com/api/v2/acme/thing/versions"


def test_a_host_that_is_not_a_provider_registry_says_so() -> None:
    transport = _Private("/api/v2/providers/", service="modules.v1")
    registry = HttpRegistry("registry.example.com", fetch=transport, sleep=lambda _: None)

    with pytest.raises(RegistryError, match=re.escape("does not advertise providers.v1")):
        registry.available_versions("acme/thing")


def test_the_public_registry_is_not_asked_to_describe_itself() -> None:
    """One request for the common case; the base is in the protocol and in the name."""
    transport = _Private("/unused/")
    registry = HttpRegistry(DEFAULT_HOST, fetch=transport, sleep=lambda _: None)

    registry.available_versions("hashicorp/tls")

    assert transport.urls == [f"https://{DEFAULT_HOST}/v1/providers/hashicorp/tls/versions"]


def test_a_token_travels_as_a_bearer_header() -> None:
    request = build_request("https://registry.example.com/v1/providers", "s3cret")

    assert request.get_header("Authorization") == "Bearer s3cret"
    assert request.get_header("User-agent", "").startswith("tfschema")


def test_no_token_means_no_authorization_header() -> None:
    request = build_request("https://registry.terraform.io/v1/providers")

    assert request.get_header("Authorization") is None


def test_a_token_is_never_sent_in_clear_text() -> None:
    """The host can come from a command line, so the scheme is checked, not assumed."""
    with pytest.raises(RegistryError, match="non-HTTPS"):
        build_request("http://registry.example.com/v1/providers", "s3cret")
