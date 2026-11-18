"""Whether a published provider version can be read here, decided before any download.

A provider version advertises the plugin protocol versions it serves and the platforms
it was built for, and the registry's versions endpoint returns both. So a version that
cannot be read here is recognized without fetching a 168 megabyte provider binary to
find out, and the reason is reported up front rather than discovered after the
download. This is also what retires the hand-written ``# no darwin arm64 binary``
comments from the old scripts: platform support is queried, never curated.

Nothing here makes a network call, and nothing here imports the code that does, so
this policy is importable without ``urllib`` and testable without a registry. The
refusal both halves of the registry raise is defined here for the same reason: a
version this platform cannot read is refused by this module, a host that will not
answer is refused by :mod:`tfschema.registry`, and neither should have to import the
other in order to say so.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from tfschema.errors import TfschemaError
from tfschema.semver import Version

#: Terraform 1.x launches providers over plugin protocol 5 or 6. Every lens in scope
#: is a 1.x release, so this is a single constant rather than a per-lens value; it
#: becomes per-lens on the day a Terraform release drops protocol 5.
TERRAFORM_PROTOCOLS: tuple[int, ...] = (5, 6)


class RegistryError(TfschemaError, RuntimeError):
    """The registry could not be reached, or would not answer.

    ``retryable`` separates a rate limit or an outage, which another attempt gets
    past on its own, from a malformed request, which will fail identically forever
    and so must surface immediately.
    """

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


@dataclass(frozen=True)
class AvailableVersion:
    """One published version, with everything needed to judge it without downloading it."""

    version: Version
    #: Major plugin protocol numbers, so ``["5.0", "6.0"]`` becomes ``(5, 6)``.
    protocols: tuple[int, ...]
    #: Platforms in Terraform's own ``os_arch`` spelling, for example ``linux_amd64``.
    platforms: frozenset[str]

    def runs_on(self, platform: str) -> bool:
        return platform in self.platforms

    def speaks_any(self) -> bool:
        return any(protocol in TERRAFORM_PROTOCOLS for protocol in self.protocols)


def ineligibility(entry: AvailableVersion, platform: str) -> str | None:
    """Why this version cannot be read here, or ``None`` if it can.

    Both answers come from registry metadata, so an unreadable version is recognized
    before anything is downloaded rather than after 168 megabytes. Platform support is
    queried, never curated: the previous generation of this tooling carried
    hand-written ``# no darwin arm64 binary`` comments that nothing kept true.
    """
    if not entry.runs_on(platform):
        built = ", ".join(sorted(entry.platforms)) or "no platforms"
        return f"no {platform} build (built for {built})"
    if entry.protocols and not entry.speaks_any():
        spoken = ", ".join(str(protocol) for protocol in entry.protocols)
        wanted = ", ".join(str(protocol) for protocol in sorted(TERRAFORM_PROTOCOLS))
        return f"speaks plugin protocol {spoken}, and Terraform speaks {wanted}"
    return None


def eligible(entries: Iterable[AvailableVersion], platform: str) -> tuple[AvailableVersion, ...]:
    """The versions that can actually be read here, ascending."""
    return tuple(
        sorted(
            (entry for entry in entries if ineligibility(entry, platform) is None),
            key=lambda entry: entry.version,
        )
    )


def require(
    entries: Iterable[AvailableVersion], version: Version, platform: str
) -> AvailableVersion:
    """One published, readable version, or an error saying which it would have to be.

    A version the registry never published and a version it cannot serve to this
    platform are different failures and are reported differently, because only one of
    them is the caller's typo.
    """
    published = {entry.version: entry for entry in entries}
    entry = published.get(version)
    if entry is None:
        readable = eligible(published.values(), platform)
        available = ", ".join(str(candidate.version) for candidate in readable) or "none"
        raise RegistryError(f"no published version {version}; readable versions are: {available}")

    reason = ineligibility(entry, platform)
    if reason is not None:
        raise RegistryError(f"{version} cannot be read here: {reason}")
    return entry
