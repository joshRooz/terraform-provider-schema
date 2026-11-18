"""The one fact about the machine, in the one spelling Terraform and the registry use."""

from __future__ import annotations

from tfschema.host import host_platform


def test_the_host_platform_is_terraforms_own_spelling() -> None:
    """The same spelling the registry uses, which is why eligibility can be computed."""
    platform = host_platform()
    operating_system, _, architecture = platform.partition("_")
    assert operating_system and architecture, platform
    assert architecture in {"amd64", "arm64", "386", "arm"}, platform
