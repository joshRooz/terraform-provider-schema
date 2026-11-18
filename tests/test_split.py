"""Splitting a schema document: the file set, the bytes, and the names it refuses."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tfschema import split as split_module
from tfschema.jsonread import DocumentError
from tfschema.semver import Version
from tfschema.split import METADATA_FILENAME, Provenance, split

from .conftest import RANDOM_ADDRESS

RANDOM_PROVENANCE = Provenance(
    address=RANDOM_ADDRESS,
    provider_version=Version.parse("3.9.1"),
    terraform_version=Version.parse("1.17.2"),
)


def relative_files(root: Path) -> list[str]:
    return sorted(str(path.relative_to(root)) for path in root.rglob("*") if path.is_file())


def test_writes_one_file_per_object(tmp_path: Path, random_3_9_1: dict[str, object]) -> None:
    result = split(random_3_9_1, tmp_path, RANDOM_PROVENANCE)

    assert relative_files(tmp_path) == [
        "_meta.json",
        "ephemeral_resource_schemas/random_bytes.json",
        "ephemeral_resource_schemas/random_password.json",
        "provider.json",
        "resource_schemas/random_bytes.json",
        "resource_schemas/random_id.json",
        "resource_schemas/random_integer.json",
        "resource_schemas/random_password.json",
        "resource_schemas/random_pet.json",
        "resource_schemas/random_shuffle.json",
        "resource_schemas/random_string.json",
        "resource_schemas/random_uuid.json",
        "resource_schemas/random_uuid4.json",
        "resource_schemas/random_uuid7.json",
    ]
    assert result.object_count == 13
    assert result.warnings == ()


def test_the_same_name_in_two_sections_stays_distinct(
    tmp_path: Path, random_3_9_1: dict[str, object]
) -> None:
    """An object name is unique only within its section, which the layout must preserve."""
    split(random_3_9_1, tmp_path, RANDOM_PROVENANCE)

    resource = json.loads((tmp_path / "resource_schemas/random_bytes.json").read_text())
    ephemeral = json.loads((tmp_path / "ephemeral_resource_schemas/random_bytes.json").read_text())
    assert resource != ephemeral


def test_metadata_describes_the_tree(tmp_path: Path, random_3_9_1: dict[str, object]) -> None:
    result = split(random_3_9_1, tmp_path, RANDOM_PROVENANCE)
    written = json.loads((tmp_path / METADATA_FILENAME).read_text(encoding="utf-8"))

    assert written == {
        "layout_version": 1,
        "provider": RANDOM_ADDRESS,
        "provider_version": "3.9.1",
        "terraform_version": "1.17.2",
        "format_version": "1.0",
        "sections": ["ephemeral_resource_schemas", "provider", "resource_schemas"],
        "empty_sections": [],
    }
    assert result.metadata.sections == (
        "ephemeral_resource_schemas",
        "provider",
        "resource_schemas",
    )


def test_the_metadata_file_is_written_last(tmp_path: Path, random_3_9_1: dict[str, object]) -> None:
    """An interrupted split must leave a tree that fails validation, not one that looks whole."""
    result = split(random_3_9_1, tmp_path, RANDOM_PROVENANCE)
    assert result.files[-1].name == METADATA_FILENAME


def test_bytes_are_deterministic(tmp_path: Path, random_3_9_1: dict[str, object]) -> None:
    first, second = tmp_path / "first", tmp_path / "second"
    split(random_3_9_1, first, RANDOM_PROVENANCE)
    split(random_3_9_1, second, RANDOM_PROVENANCE)

    for name in relative_files(first):
        assert (first / name).read_bytes() == (second / name).read_bytes(), name


@pytest.mark.parametrize(
    "name", ["provider.json", "resource_schemas/random_pet.json", METADATA_FILENAME]
)
def test_every_file_is_sorted_indented_and_newline_terminated(
    tmp_path: Path, random_3_9_1: dict[str, object], name: str
) -> None:
    split(random_3_9_1, tmp_path, RANDOM_PROVENANCE)
    text = (tmp_path / name).read_text(encoding="utf-8")

    assert text.endswith("}\n")
    assert not text.endswith("\n\n")
    assert "\r" not in text
    assert text == json.dumps(json.loads(text), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def test_an_empty_section_is_recorded_rather_than_written(tmp_path: Path) -> None:
    """Git cannot track an empty directory, so the metadata is the only possible record."""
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

    result = split(document, tmp_path, RANDOM_PROVENANCE)

    assert result.metadata.empty_sections == ("functions",)
    assert "functions" in result.metadata.sections
    assert not (tmp_path / "functions").exists()


def test_an_unrecognized_section_fails_until_it_is_allowed(tmp_path: Path) -> None:
    document: dict[str, Any] = {
        "format_version": "1.0",
        "provider_schemas": {
            RANDOM_ADDRESS: {
                "provider": {"version": 0},
                "telepathy_schemas": {"random_hunch": {"version": 0}},
            }
        },
    }

    with pytest.raises(DocumentError, match="unrecognized section"):
        split(document, tmp_path / "refused", RANDOM_PROVENANCE)

    result = split(document, tmp_path / "allowed", RANDOM_PROVENANCE, allow_new_sections=True)
    assert (tmp_path / "allowed/telepathy_schemas/random_hunch.json").is_file()
    assert "telepathy_schemas" in result.metadata.sections


@pytest.mark.parametrize(
    ("name", "why"),
    [
        ("../escape", "path traversal"),
        ("nested/name", "a path separator"),
        (".hidden", "a leading dot"),
        ("", "an empty name"),
        ("space name", "a space, which is legal on disk but not in this allowlist"),
        ("colon:name", "a character illegal on a Windows checkout"),
        ("star*name", "a shell glob character"),
    ],
)
def test_hostile_object_names_are_refused(tmp_path: Path, name: str, why: str) -> None:
    document = {
        "format_version": "1.0",
        "provider_schemas": {RANDOM_ADDRESS: {"resource_schemas": {name: {"version": 0}}}},
    }

    with pytest.raises(DocumentError, match="not a plain file name"):
        split(document, tmp_path, RANDOM_PROVENANCE)
    # The destination is created by the fixture, so the property under test is that
    # the split put nothing in it: names are validated before any file is opened.
    assert list(tmp_path.iterdir()) == [], f"{why}: nothing may be written once a name is refused"


def test_case_insensitive_collisions_are_refused(tmp_path: Path) -> None:
    document = {
        "format_version": "1.0",
        "provider_schemas": {
            RANDOM_ADDRESS: {
                "resource_schemas": {"random_pet": {"version": 0}, "Random_Pet": {"version": 0}}
            }
        },
    }

    with pytest.raises(DocumentError, match="collide on a case-insensitive filesystem"):
        split(document, tmp_path, RANDOM_PROVENANCE)


def test_a_missing_address_lists_what_the_document_describes(
    tmp_path: Path, random_3_9_1: dict[str, object]
) -> None:
    provenance = Provenance(
        address="registry.terraform.io/hashicorp/aws",
        provider_version=Version.parse("6.73.0"),
        terraform_version=Version.parse("1.17.2"),
    )

    with pytest.raises(DocumentError, match=f"it describes: {RANDOM_ADDRESS}"):
        split(random_3_9_1, tmp_path, provenance)


@pytest.mark.parametrize(
    ("document", "expected"),
    [
        ({"provider_schemas": {}}, "is missing format_version"),
        ({"format_version": "1.0"}, "is missing provider_schemas"),
        ({"format_version": "1.0", "provider_schemas": {}, "extra": 1}, "unknown key(s) extra"),
        ({"format_version": "1.0", "provider_schemas": []}, "must be an object, got list"),
        ({"format_version": "", "provider_schemas": {}}, "must be a non-empty string"),
    ],
)
def test_a_malformed_document_is_refused(
    tmp_path: Path, document: dict[str, Any], expected: str
) -> None:
    with pytest.raises(DocumentError) as error:
        split(document, tmp_path, RANDOM_PROVENANCE)
    assert expected in str(error.value)


def test_an_oversized_object_warns_and_then_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, random_3_9_1: dict[str, object]
) -> None:
    """The thresholds exist because one real AWS resource is legitimately 27.5 MB."""
    monkeypatch.setattr(split_module, "WARN_FILE_BYTES", 2048)
    result = split(random_3_9_1, tmp_path / "warned", RANDOM_PROVENANCE)
    assert any("unusually large" in warning for warning in result.warnings)

    monkeypatch.setattr(split_module, "FAIL_FILE_BYTES", 2048)
    with pytest.raises(DocumentError, match="byte ceiling"):
        split(random_3_9_1, tmp_path / "failed", RANDOM_PROVENANCE)


def test_a_populated_destination_is_warned_about_not_refused(
    tmp_path: Path, random_3_9_1: dict[str, object]
) -> None:
    """The tree is written whole, so what an earlier export left is still there.

    Warned rather than refused, because the write itself is well defined and a
    caller who knows the directory is theirs is not wrong. ``merge`` is the command
    that does refuse it, and the warning is what connects the two.
    """
    stale = tmp_path / "tree"
    stale.mkdir()
    (stale / "resource_schemas").mkdir()
    (stale / "resource_schemas/random_gone.json").write_text("{}", encoding="utf-8")

    result = split(random_3_9_1, stale, RANDOM_PROVENANCE)

    assert len(result.warnings) == 1
    assert "was not empty (resource_schemas)" in result.warnings[0]
    assert "merge will read it back as part of this one" in result.warnings[0]
    # The split still wrote its own tree in full, and the stale object is still there
    # for merge to trip over, which is the whole point of saying so.
    assert (stale / METADATA_FILENAME).is_file()
    assert (stale / "resource_schemas/random_gone.json").is_file()


def test_an_absent_or_empty_destination_is_the_documented_case(
    tmp_path: Path, random_3_9_1: dict[str, object]
) -> None:
    """Neither of the two states the help text asks for may say anything."""
    empty = tmp_path / "empty"
    empty.mkdir()

    assert split(random_3_9_1, empty, RANDOM_PROVENANCE).warnings == ()
    assert split(random_3_9_1, tmp_path / "absent", RANDOM_PROVENANCE).warnings == ()


def test_a_populated_destination_names_only_a_few_of_its_entries(
    tmp_path: Path, random_3_9_1: dict[str, object]
) -> None:
    """A warning is one line, so a directory of many files is counted rather than listed."""
    crowded = tmp_path / "tree"
    crowded.mkdir()
    for index in range(7):
        (crowded / f"leftover-{index}.json").write_text("{}", encoding="utf-8")

    warning = split(random_3_9_1, crowded, RANDOM_PROVENANCE).warnings[0]

    assert "leftover-0.json, leftover-1.json, leftover-2.json, and 4 more" in warning
    assert "leftover-3.json" not in warning
