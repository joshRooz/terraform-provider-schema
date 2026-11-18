"""Manifest validation, and the names derived from it.

The derivation tests are regression guards rather than tautologies: a cell's label
and export directory appear in output a reader relies on, so changing either one
silently is worth catching here.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from tfschema import manifest as manifest_reader
from tfschema.manifest import DEFAULT_MANIFEST, ManifestError
from tfschema.scope import Cell, Lens, ScopeError
from tfschema.semver import Version

from .conftest import REPOSITORY_ROOT


def document(**overrides: Any) -> dict[str, Any]:
    """A minimal valid manifest, with whole subtrees replaceable per test case."""
    base: dict[str, Any] = {
        "layout_version": 1,
        "terraform": {"lenses": [{"version": "1.17.2"}]},
        "defaults": {"registry_host": "registry.terraform.io", "platform": "linux_amd64"},
        "providers": [{"source": "hashicorp/random"}],
    }
    base.update(overrides)
    return base


def aws_cell() -> Cell:
    """The declared ``aws/1.17`` cell, whose derived names appear in output."""
    manifest = manifest_reader.load(REPOSITORY_ROOT / DEFAULT_MANIFEST)
    return Cell(
        provider=manifest.provider("aws"),
        lens=manifest.lens("1.17"),
        registry_host=manifest.defaults.registry_host,
        platform=manifest.defaults.platform,
    )


def test_the_repository_manifest_is_valid() -> None:
    manifest = manifest_reader.load(REPOSITORY_ROOT / DEFAULT_MANIFEST)

    assert [lens.label for lens in manifest.lenses] == ["1.17", "1.7"]
    assert [provider.name for provider in manifest.providers] == ["aws", "azurerm", "random", "tls"]
    assert manifest.default_lens.version == Version.parse("1.17.2")


def test_derived_paths_and_names() -> None:
    cell = aws_cell()

    assert str(cell.directory) == "1.17/registry.terraform.io/hashicorp/aws"
    assert cell.provider_address == "registry.terraform.io/hashicorp/aws"
    assert cell.label == "aws/1.17"


def test_a_cell_can_be_moved_to_another_lens() -> None:
    """The matrix is built this way: one provider, read through several lenses."""
    cell = aws_cell()

    moved = cell.with_lens(Lens.parse("1.12.2"))
    assert moved.label == "aws/1.12"
    assert moved.provider == cell.provider
    assert str(moved.directory) == "1.12/registry.terraform.io/hashicorp/aws"


def test_lookup_by_name_and_label() -> None:
    manifest = manifest_reader.load(REPOSITORY_ROOT / DEFAULT_MANIFEST)

    assert manifest.provider("azurerm").source == "hashicorp/azurerm"
    assert manifest.lens("1.7").version == Version.parse("1.7.5")
    assert manifest.lens("1.7.5").version == Version.parse("1.7.5")
    with pytest.raises(ScopeError, match=r"no provider named 'google'.*declared: aws"):
        manifest.provider("google")


def test_an_undeclared_lens_is_read_ad_hoc() -> None:
    """The manifest declares the default matrix, not the limit of it."""
    manifest = manifest_reader.load(REPOSITORY_ROOT / DEFAULT_MANIFEST)

    assert manifest.lens("1.12.2") == Lens(Version.parse("1.12.2"))
    with pytest.raises(ScopeError, match="not a Terraform version"):
        manifest.lens("1.12")


def test_the_platform_defaults_to_this_host() -> None:
    """Declaring it is optional, because eligibility is filtered against it.

    A declared platform that disagrees with the machine would offer versions that
    cannot actually be read here, which is exactly the trap the previous manifest
    set by pinning linux_amd64 on an arm64 host.
    """
    declared = document()
    del declared["defaults"]["platform"]

    platform = manifest_reader.from_object(declared).defaults.platform
    assert re.fullmatch(r"[a-z0-9]+_[a-z0-9]+", platform), platform


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"layout_version": 2}, "writes layout_version 1"),
        ({"layout_version": "1"}, "must be an integer"),
        ({"unexpected": True}, "unknown key(s) unexpected"),
        ({"terraform": {"lenses": []}}, "at least one Terraform version"),
        ({"terraform": {"lenses": [{"version": "1.17"}]}}, "not a semantic version"),
        ({"terraform": {"lenses": [{}]}}, "is missing version"),
        ({"terraform": {"lenses": [{"version": "1.17.2", "label": "x"}]}}, "unknown key(s) label"),
        (
            {"terraform": {"lenses": [{"version": "1.17.2"}, {"version": "1.17.0"}]}},
            "declares the lens label 1.17 twice",
        ),
        (
            {"terraform": {"lenses": [{"version": "1.17.2"}, {"version": "1.17.2"}]}},
            "declares the Terraform version 1.17.2 twice",
        ),
        ({"providers": []}, "at least one provider"),
        ({"providers": {}}, "must be a list"),
        ({"providers": [{"source": "random"}]}, "must look like 'namespace/name'"),
        ({"providers": [{"source": "hashicorp/random", "floor": "1.0.0"}]}, "unknown key(s) floor"),
        (
            {"providers": [{"source": "hashicorp/random"}, {"source": "other/random"}]},
            "declares the provider name random twice",
        ),
        (
            {"defaults": {"registry_host": "registry.terraform.io/v1"}},
            "must be a bare hostname, with no scheme, port or path",
        ),
        (
            {"defaults": {"registry_host": "Registry.Example.com:8443"}},
            "must be a bare hostname, with no scheme, port or path",
        ),
        (
            {"defaults": {"registry_host": "registry.terraform.io", "platform": "linux-amd64"}},
            "must look like 'linux_amd64'",
        ),
        ({"defaults": {"platform": "linux_amd64"}}, "is missing registry_host"),
    ],
)
def test_rejects_a_bad_manifest(overrides: dict[str, Any], expected: str) -> None:
    # The table holds literal message fragments, not patterns, so that a maintainer
    # reading a failure sees the text the tool actually prints.
    with pytest.raises(ManifestError, match=re.escape(expected)):
        manifest_reader.from_object(document(**overrides))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("{not json", "not valid JSON"),
        ("[]", "must be an object, got list"),
        ('"scope"', "must be an object, got str"),
    ],
)
def test_rejects_unparseable_input(text: str, expected: str) -> None:
    with pytest.raises(ManifestError, match=expected):
        manifest_reader.loads(text, origin="test")


def test_reports_a_missing_file_with_its_path(tmp_path: Path) -> None:
    with pytest.raises(ManifestError, match="cannot read the manifest at"):
        manifest_reader.load(tmp_path / "absent.json")


def test_the_repository_manifest_is_canonically_formatted() -> None:
    """A hand-edited manifest stays readable; a mangled one is caught by review, not here."""
    text = (REPOSITORY_ROOT / DEFAULT_MANIFEST).read_text(encoding="utf-8")
    assert text.endswith("\n")
    assert json.loads(text)["layout_version"] == 1


def test_an_absent_manifest_at_the_default_path_is_not_an_error(tmp_path: Path) -> None:
    """A command line can say everything the manifest would have said."""
    manifest = manifest_reader.load_optional(tmp_path / "providers.json")

    assert manifest.providers == ()
    assert manifest.lenses == ()
    assert manifest.defaults.registry_host == "registry.terraform.io"


def test_a_manifest_that_exists_but_is_broken_is_still_an_error(tmp_path: Path) -> None:
    """Tolerating one would let a typo change which provider or Terraform was read."""
    path = tmp_path / "providers.json"
    path.write_text('{"layout_version": 7}', encoding="utf-8")

    with pytest.raises(ManifestError):
        manifest_reader.load_optional(path)


@pytest.mark.parametrize(
    ("text", "source", "host"),
    [
        ("hashicorp/aws", "hashicorp/aws", None),
        ("registry.terraform.io/hashicorp/aws", "hashicorp/aws", "registry.terraform.io"),
        ("registry.example.com/acme/thing", "acme/thing", "registry.example.com"),
        ("Registry.Example.com/acme/thing", "acme/thing", "registry.example.com"),
        ("REGISTRY.TERRAFORM.IO/hashicorp/aws", "hashicorp/aws", "registry.terraform.io"),
    ],
)
def test_a_provider_can_be_named_in_full(text: str, source: str, host: str | None) -> None:
    spec, named_host = manifest_reader.provider_address(text)

    assert spec.source == source
    assert (spec.namespace, spec.name) == tuple(source.split("/"))
    assert named_host == host


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("aws", "not a provider address"),
        ("a/b/c/d", "not a provider address"),
        ("HOST!/hashicorp/aws", "is not a hostname"),
        ("-bad/aws", "must each start with a letter or digit"),
    ],
)
def test_a_malformed_address_is_refused_by_name(text: str, why: str) -> None:
    with pytest.raises(ManifestError, match=re.escape(why)):
        manifest_reader.provider_address(text)


def test_a_host_is_folded_but_a_source_is_left_as_typed() -> None:
    """A hostname is case-insensitive by specification; a registry path need not be.

    Folding the host keeps one registry one string, in URLs and in the export tree
    alike, while a namespace and a name reach a private registry as they were typed.
    """
    spec, host = manifest_reader.provider_address("Registry.Example.com/Acme/Thing")

    assert host == "registry.example.com"
    assert spec.source == "Acme/Thing"
    assert (spec.namespace, spec.name) == ("Acme", "Thing")


def test_a_declared_registry_host_is_folded_to_lowercase() -> None:
    """So that one declared registry is one directory on export, not two."""
    declared = document(defaults={"registry_host": "Registry.Example.com"})

    assert manifest_reader.from_object(declared).defaults.registry_host == "registry.example.com"


def test_nothing_declared_says_how_to_ask_instead_of_listing_an_empty_set() -> None:
    empty = manifest_reader.empty()

    with pytest.raises(ScopeError, match=re.escape("name it in full, for example hashicorp/aws")):
        empty.provider("aws")
    with pytest.raises(ScopeError, match="no patch to resolve to"):
        empty.lens("1.17")
    # An exact version needs nothing declared, which is the point.
    assert str(empty.lens("1.17.2")) == "1.17.2"
