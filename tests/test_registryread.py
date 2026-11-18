"""Reading a registry reply, against real responses and with no network in sight.

The retry policy and discovery around these readers are pinned in ``test_registry``.
"""

from __future__ import annotations

import pytest

from tfschema.jsonread import DocumentError
from tfschema.registryread import (
    parse_available_versions,
    parse_platforms,
    parse_protocols,
)

from .conftest import load_registry_fixture


def test_reads_a_real_versions_response() -> None:
    document = load_registry_fixture("hashicorp-tls-versions.json")

    versions = parse_available_versions(document, where="hashicorp/tls")

    assert len(versions) == 30
    assert [entry.version for entry in versions] == sorted(entry.version for entry in versions)
    newest = versions[-1]
    assert newest.runs_on("linux_amd64")
    assert newest.speaks_any()


def test_the_one_malformed_protocols_record_is_read_correctly() -> None:
    """AWS 2.70.3 reports ["4.0,5.0"]; its neighbor reports ["4.0", "5.0"].

    Splitting only on the dot reads the malformed record as protocol 4 alone, which
    would silently drop a readable version.
    """
    document = load_registry_fixture("hashicorp-aws-versions-slice.json")
    versions = {
        str(entry.version): entry
        for entry in parse_available_versions(document, where="hashicorp/aws")
    }

    assert versions["2.70.3"].protocols == (4, 5)
    assert versions["2.70.4"].protocols == (4, 5)
    assert versions["2.70.3"].speaks_any()


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (["5.0"], (5,)),
        (["5.0", "6.0"], (5, 6)),
        (["6.0", "5.0"], (5, 6)),
        (["4.0,5.0"], (4, 5)),
        (["4.0, 5.0"], (4, 5)),
        (["6"], (6,)),
        (["5.0", "5.0"], (5,)),
        ([], ()),
        (None, ()),
    ],
)
def test_protocol_parsing(value: object, expected: tuple[int, ...]) -> None:
    assert parse_protocols(value, "protocols") == expected


@pytest.mark.parametrize("value", [["five"], [5], ["5.0", None], "5.0"])
def test_protocol_parsing_refuses_nonsense(value: object) -> None:
    with pytest.raises(DocumentError):
        parse_protocols(value, "protocols")


def test_platforms_are_rendered_the_way_terraform_spells_them() -> None:
    value = [{"os": "linux", "arch": "amd64"}, {"os": "darwin", "arch": "arm64"}]
    assert parse_platforms(value, "platforms") == frozenset({"linux_amd64", "darwin_arm64"})
    assert parse_platforms(None, "platforms") == frozenset()


@pytest.mark.parametrize("value", [[{"os": "linux"}], [{"os": "linux", "arch": 64}], ["linux"]])
def test_platform_parsing_refuses_nonsense(value: object) -> None:
    with pytest.raises(DocumentError):
        parse_platforms(value, "platforms")


def test_an_unexpected_top_level_field_is_a_loud_failure() -> None:
    """A new field in the registry response is reviewed, not ignored."""
    with pytest.raises(DocumentError, match="unknown key"):
        parse_available_versions({"versions": [], "surprise": True}, where="where")
