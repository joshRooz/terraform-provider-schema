"""Reassembly: the round trip that proves the split loses nothing, and tree integrity."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tfschema.jsonread import DocumentError
from tfschema.merge import merge, read_metadata
from tfschema.semver import Version
from tfschema.split import METADATA_FILENAME, Provenance, split

from .conftest import RANDOM_ADDRESS, TLS_ADDRESS, load_fixture


@pytest.mark.parametrize(
    ("fixture", "address", "provider_version"),
    [
        ("random-3.9.1.json", RANDOM_ADDRESS, "3.9.1"),
        ("random-3.8.0.json", RANDOM_ADDRESS, "3.8.0"),
        ("tls-4.4.0.json", TLS_ADDRESS, "4.4.0"),
    ],
)
def test_the_round_trip_is_lossless(
    tmp_path: Path, fixture: str, address: str, provider_version: str
) -> None:
    """Every object, every key and every value survives the explosion and reassembly."""
    document = load_fixture(fixture)
    provenance = Provenance(
        address=address,
        provider_version=Version.parse(provider_version),
        terraform_version=Version.parse("1.17.2"),
    )

    split(document, tmp_path, provenance)

    assert merge(tmp_path) == document


def test_an_empty_section_round_trips_as_an_empty_map(tmp_path: Path) -> None:
    document = {
        "format_version": "1.0",
        "provider_schemas": {
            RANDOM_ADDRESS: {
                "provider": {"version": 0},
                "resource_schemas": {"random_pet": {"version": 0}},
                "functions": {},
            }
        },
    }
    provenance = Provenance(
        address=RANDOM_ADDRESS,
        provider_version=Version.parse("3.9.1"),
        terraform_version=Version.parse("1.17.2"),
    )

    split(document, tmp_path, provenance)

    assert merge(tmp_path) == document


def test_metadata_is_read_back_as_written(tmp_path: Path, random_3_9_1: dict[str, object]) -> None:
    provenance = Provenance(
        address=RANDOM_ADDRESS,
        provider_version=Version.parse("3.9.1"),
        terraform_version=Version.parse("1.17.2"),
    )
    written = split(random_3_9_1, tmp_path, provenance)

    assert read_metadata(tmp_path) == written.metadata


def test_a_directory_without_metadata_is_not_a_cell(tmp_path: Path) -> None:
    (tmp_path / "resource_schemas").mkdir()
    with pytest.raises(DocumentError, match=f"has no {METADATA_FILENAME}"):
        merge(tmp_path)


def test_a_stale_layout_version_is_refused(tmp_path: Path, random_3_9_1: dict[str, object]) -> None:
    """A layout change must be a loud, reviewable event rather than a quiet reinterpretation."""
    provenance = Provenance(
        address=RANDOM_ADDRESS,
        provider_version=Version.parse("3.9.1"),
        terraform_version=Version.parse("1.17.2"),
    )
    split(random_3_9_1, tmp_path, provenance)

    path = tmp_path / METADATA_FILENAME
    metadata = json.loads(path.read_text(encoding="utf-8"))
    metadata["layout_version"] = 2
    path.write_text(json.dumps(metadata), encoding="utf-8")

    with pytest.raises(DocumentError, match="declares layout_version 2"):
        merge(tmp_path)


@pytest.mark.parametrize(
    ("relative", "expected"),
    [
        ("NOTES.md", "is not accounted for"),
        ("resource_schemas/NOTES.md", "is not a schema object file"),
        ("unexpected_schemas/random_pet.json", "is not accounted for"),
    ],
)
def test_anything_unaccounted_for_is_refused(
    tmp_path: Path, random_3_9_1: dict[str, object], relative: str, expected: str
) -> None:
    """A cell directory is regenerated wholesale, so a stray file would be destroyed silently."""
    provenance = Provenance(
        address=RANDOM_ADDRESS,
        provider_version=Version.parse("3.9.1"),
        terraform_version=Version.parse("1.17.2"),
    )
    split(random_3_9_1, tmp_path, provenance)

    stray = tmp_path / relative
    stray.parent.mkdir(parents=True, exist_ok=True)
    stray.write_text("not a schema object\n", encoding="utf-8")

    with pytest.raises(DocumentError, match=expected):
        merge(tmp_path)


def test_a_missing_section_directory_is_refused(
    tmp_path: Path, random_3_9_1: dict[str, object]
) -> None:
    provenance = Provenance(
        address=RANDOM_ADDRESS,
        provider_version=Version.parse("3.9.1"),
        terraform_version=Version.parse("1.17.2"),
    )
    split(random_3_9_1, tmp_path, provenance)

    for path in sorted((tmp_path / "resource_schemas").iterdir()):
        path.unlink()
    (tmp_path / "resource_schemas").rmdir()

    with pytest.raises(DocumentError, match="no resource_schemas/ directory is present"):
        merge(tmp_path)


def test_a_missing_singular_file_is_refused(
    tmp_path: Path, random_3_9_1: dict[str, object]
) -> None:
    provenance = Provenance(
        address=RANDOM_ADDRESS,
        provider_version=Version.parse("3.9.1"),
        terraform_version=Version.parse("1.17.2"),
    )
    split(random_3_9_1, tmp_path, provenance)
    (tmp_path / "provider.json").unlink()

    with pytest.raises(DocumentError, match=r"provider\.json is listed in the metadata"):
        merge(tmp_path)


def test_a_stale_object_in_a_shared_section_is_read_back_silently(tmp_path: Path) -> None:
    """Why a populated destination is worth warning about: nothing downstream catches this.

    The metadata records section names, not object names, so a section the new export
    also writes is globbed and whatever an earlier export left in it comes back as
    though this version had it. A stale section *directory* is caught, because
    ``_meta.json`` does name those; a stale object inside a live section is not.
    """
    tree = tmp_path / "tree"
    split(load_fixture("random-3.9.1.json"), tree, _provenance("3.9.1"))
    split(load_fixture("random-3.8.0.json"), tree, _provenance("3.8.0"))

    clean = tmp_path / "clean"
    split(load_fixture("random-3.8.0.json"), clean, _provenance("3.8.0"))

    # 3.8.0 has no ephemeral random_bytes; 3.9.1 added it, and it survived the second
    # split because ephemeral_resource_schemas is a section both versions have.
    assert "random_bytes" in _ephemeral(merge(tree))
    assert "random_bytes" not in _ephemeral(merge(clean))


def test_a_stale_section_directory_is_refused(tmp_path: Path) -> None:
    """The half of the same mistake that ``_meta.json`` does catch."""
    tree = tmp_path / "tree"
    split(load_fixture("random-3.9.1.json"), tree, _provenance("3.9.1"))
    (tree / "functions").mkdir()
    (tree / "functions/leftover.json").write_text("{}", encoding="utf-8")

    with pytest.raises(DocumentError, match="functions is not accounted for"):
        merge(tree)


def _ephemeral(merged: dict[str, object]) -> dict[str, object]:
    """One section of a merged document, read with the shape stated rather than assumed."""
    schemas = merged["provider_schemas"]
    assert isinstance(schemas, dict)
    provider = schemas[RANDOM_ADDRESS]
    assert isinstance(provider, dict)
    section = provider["ephemeral_resource_schemas"]
    assert isinstance(section, dict)
    return section


def _provenance(provider_version: str) -> Provenance:
    return Provenance(
        address=RANDOM_ADDRESS,
        provider_version=Version.parse(provider_version),
        terraform_version=Version.parse("1.17.2"),
    )
