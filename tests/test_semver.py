"""Version precedence, including the two orderings that look right and are not."""

from __future__ import annotations

import pytest

from tfschema.semver import InvalidVersionError, Version


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1.0.0", (1, 0, 0, (), "")),
        ("6.73.0", (6, 73, 0, (), "")),
        ("0.0.1", (0, 0, 1, (), "")),
        ("5.0.0-beta1", (5, 0, 0, ("beta1",), "")),
        ("5.0.0-rc.2", (5, 0, 0, ("rc", "2"), "")),
        ("1.17.0-rc2", (1, 17, 0, ("rc2",), "")),
        ("1.2.3+build.5", (1, 2, 3, (), "build.5")),
        ("  3.9.1  ", (3, 9, 1, (), "")),
    ],
)
def test_parses_valid_versions(text: str, expected: tuple[object, ...]) -> None:
    version = Version.parse(text)
    assert (
        version.major,
        version.minor,
        version.patch,
        version.prerelease,
        version.build,
    ) == expected


@pytest.mark.parametrize(
    "text",
    [
        "v6.73.0",  # tags carry the prefix; the one reader of tags strips it explicitly
        "6.73",
        "6.73.0.1",
        "06.73.0",  # leading zeroes are not semantic versions
        "latest",
        "",
        "6.73.0-",
        "6.73.0+",
    ],
)
def test_rejects_invalid_versions(text: str) -> None:
    with pytest.raises(InvalidVersionError, match="not a semantic version"):
        Version.parse(text)


@pytest.mark.parametrize(
    ("lower", "higher", "why"),
    [
        ("6.9.0", "6.10.0", "minor numbers compare numerically, not as text"),
        ("6.9.0", "6.69.1", "the trap a lexical sort falls into"),
        ("5.0.0-beta1", "5.0.0", "a pre-release precedes its own release"),
        ("5.0.0-alpha", "5.0.0-beta", "alphanumeric identifiers compare lexically"),
        ("5.0.0-rc.1", "5.0.0-rc.2", "numeric identifiers compare numerically"),
        ("5.0.0-rc.2", "5.0.0-rc.10", "and so 10 follows 2"),
        ("5.0.0-rc", "5.0.0-rc.1", "a shorter identifier list precedes a longer prefix match"),
        ("5.0.0-1", "5.0.0-alpha", "numeric identifiers rank below alphanumeric ones"),
        ("3.76.1", "4.0.0", "a late 3.x release still precedes the 4.0.0 floor"),
        ("2.99.0", "3.0.0", ""),
    ],
)
def test_precedence(lower: str, higher: str, why: str) -> None:
    assert Version.parse(lower) < Version.parse(higher), why
    assert Version.parse(higher) > Version.parse(lower), why
    assert Version.parse(lower) != Version.parse(higher)


def test_build_metadata_is_held_but_ignored_in_precedence() -> None:
    plain = Version.parse("1.2.3")
    built = Version.parse("1.2.3+build.5")
    assert built.build == "build.5"
    assert plain == built
    assert not plain < built
    assert hash(plain) == hash(built)


def test_sorting_a_real_lineage_is_ascending() -> None:
    declared = ["4.0.0", "3.76.1", "6.73.0", "6.9.0", "6.69.1", "5.0.0", "5.0.0-beta1"]
    ordered = [str(version) for version in sorted(Version.parse(text) for text in declared)]
    assert ordered == ["3.76.1", "4.0.0", "5.0.0-beta1", "5.0.0", "6.9.0", "6.69.1", "6.73.0"]


@pytest.mark.parametrize(
    ("text", "minor_series"),
    [
        ("6.73.0", "6.73"),
        ("1.17.2", "1.17"),
        ("1.7.5", "1.7"),
        ("5.0.0-beta1", "5.0"),
    ],
)
def test_the_minor_series_names_the_lens(text: str, minor_series: str) -> None:
    assert Version.parse(text).minor_series == minor_series


@pytest.mark.parametrize("text", ["6.73.0", "5.0.0-rc.2", "1.2.3+build.5"])
def test_string_round_trip(text: str) -> None:
    assert str(Version.parse(text)) == text
