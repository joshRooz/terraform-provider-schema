"""Semantic version parsing and precedence.

This is the only place in the package that decides which of two versions is newer.
That matters more than it looks: a comparison names an older and a newer side, and
an ordering bug does not raise an error, it silently reports a release backward.

Two concrete traps motivate keeping the rule in one module. A lexical sort places
6.9.0 after 6.69.1, which reverses roughly every provider lineage here. And
``sort --version-sort``, the usual shell remedy, places 5.0.0 before 5.0.0-beta1,
which is backward: a pre-release precedes its own release.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: Semantic versioning 2.0.0, with no tolerance for a leading "v". Tags carry the
#: prefix and registry responses do not, so the single place that reads a tag strips
#: it explicitly rather than every caller guessing.
_VERSION = re.compile(
    r"""
    ^
    (?P<major>0|[1-9]\d*)\.
    (?P<minor>0|[1-9]\d*)\.
    (?P<patch>0|[1-9]\d*)
    (?:-(?P<prerelease>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?
    (?:\+(?P<build>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?
    $
    """,
    re.VERBOSE,
)


class InvalidVersionError(ValueError):
    """A string is not a semantic version."""


#: How a version compares: core numbers, then a flag separating a release from a
#: pre-release, then the ranked pre-release identifiers.
PrecedenceKey = tuple[int, int, int, int, tuple[tuple[int, int, str], ...]]


@dataclass(frozen=True, eq=False, repr=False)
class Version:
    """One semantic version, ordered by semantic versioning precedence.

    Equality is precedence equality, so build metadata is held for fidelity but
    ignored in comparisons, exactly as the specification requires. No provider
    version observed in the registry carries build metadata; it is accepted rather
    than discarded so that parsing never loses information.
    """

    major: int
    minor: int
    patch: int
    prerelease: tuple[str, ...] = ()
    build: str = ""

    @classmethod
    def parse(cls, text: str) -> Version:
        match = _VERSION.match(text.strip())
        if match is None:
            raise InvalidVersionError(f"not a semantic version: {text!r}")
        prerelease = match["prerelease"]
        return cls(
            major=int(match["major"]),
            minor=int(match["minor"]),
            patch=int(match["patch"]),
            prerelease=tuple(prerelease.split(".")) if prerelease else (),
            build=match["build"] or "",
        )

    @property
    def minor_series(self) -> str:
        """The ``major.minor`` label, which is how a Terraform lens is named.

        Terraform's schema output changes when a capability lands, and capabilities
        land in minor releases, so the minor series explains a lens's content while a
        routine patch bump leaves the layout untouched.
        """
        return f"{self.major}.{self.minor}"

    def _precedence(self) -> PrecedenceKey:
        if not self.prerelease:
            # A release outranks every pre-release of the same core version, so the
            # release sorts high at this position and its identifier list is unused.
            return (self.major, self.minor, self.patch, 1, ())
        return (
            self.major,
            self.minor,
            self.patch,
            0,
            tuple(_identifier(part) for part in self.prerelease),
        )

    def __str__(self) -> str:
        core = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            core += "-" + ".".join(self.prerelease)
        if self.build:
            core += "+" + self.build
        return core

    def __repr__(self) -> str:
        return f"Version({str(self)!r})"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._precedence() == other._precedence()

    def __hash__(self) -> int:
        return hash(self._precedence())

    def __lt__(self, other: Version) -> bool:
        return self._precedence() < other._precedence()

    def __gt__(self, other: Version) -> bool:
        return self._precedence() > other._precedence()


def parse_at(text: str, where: str, error: type[Exception]) -> Version:
    """A version, with the place it came from named in the refusal.

    Four readers above this one parse a version out of something foreign — a command
    line, a manifest, a registry reply, Terraform's own JSON — and each said the same
    sentence in its own currency: ``<where>: not a semantic version: '1.x'``. The
    exception type is a parameter rather than an import so that this module, which is
    the bottom layer, does not learn about the error types of the layers above it.
    """
    try:
        return Version.parse(text)
    except InvalidVersionError as invalid:
        raise error(f"{where}: {invalid}") from invalid


def _identifier(part: str) -> tuple[int, int, str]:
    """Rank one pre-release identifier.

    Numeric identifiers compare numerically and rank below alphanumeric ones, so the
    leading flag separates the two kinds before the values are ever compared.
    """
    if part.isdigit():
        return (0, int(part), "")
    return (1, 0, part)
