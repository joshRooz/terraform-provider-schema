"""The ``split`` command: the report it prints, and the address it will not guess.

``split`` the function is pinned in ``test_split``; this is the command around it,
driven through ``main``. It needs neither network nor Terraform, so nothing here is
faked: the only things between the command line and the splitter are the file read,
the provenance and the address inference, and each of those is what is pinned.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tfschema.cli import main

from .conftest import FIXTURES, RANDOM_ADDRESS, TLS_ADDRESS

RANDOM_DOCUMENT = str(FIXTURES / "random-3.9.1.json")


def write_document(path: Path, document: object) -> str:
    """One schema document on disk, which is what this command takes."""
    path.write_text(json.dumps(document), encoding="utf-8")
    return str(path)


def split_arguments(document: str, out: Path, *extra: str) -> list[str]:
    """The command line, with the two versions a document cannot carry itself."""
    return [
        "split",
        document,
        "--out",
        str(out),
        "--provider-version",
        "3.9.1",
        "--terraform-version",
        "1.17.2",
        *extra,
    ]


def test_split_reports_the_tree_it_wrote(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "tree"

    status = main(split_arguments(RANDOM_DOCUMENT, out))

    assert status == 0
    assert capsys.readouterr().out == (
        f"{out}: 13 objects in 3 sections\n"
        "  sections ephemeral_resource_schemas, provider, resource_schemas\n"
    )


def test_the_address_is_inferred_when_a_document_describes_one_provider(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A generated document describes a single-provider configuration, which is the normal case."""
    out = tmp_path / "tree"

    assert main(split_arguments(RANDOM_DOCUMENT, out)) == 0
    capsys.readouterr()

    written = json.loads((out / "_meta.json").read_text(encoding="utf-8"))
    assert written["provider"] == RANDOM_ADDRESS
    assert written["provider_version"] == "3.9.1"
    assert written["terraform_version"] == "1.17.2"


def test_an_empty_section_is_named_in_the_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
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
    path = write_document(tmp_path / "schema.json", document)
    out = tmp_path / "tree"

    status = main(split_arguments(path, out))

    assert status == 0
    assert capsys.readouterr().out == (
        f"{out}: 2 objects in 3 sections\n"
        "  sections functions, provider, resource_schemas\n"
        "  empty    functions\n"
    )


def test_one_provider_of_several_is_named_rather_than_chosen(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = {
        "format_version": "1.0",
        "provider_schemas": {
            RANDOM_ADDRESS: {"provider": {"version": 0}},
            TLS_ADDRESS: {"provider": {"version": 1}},
        },
    }
    path = write_document(tmp_path / "schema.json", document)

    refused = main(split_arguments(path, tmp_path / "refused"))
    assert refused == 1
    assert capsys.readouterr().err == (
        f"error: {path} describes 2 providers "
        f"({RANDOM_ADDRESS}, {TLS_ADDRESS}); name one with --address\n"
    )

    named = main(split_arguments(path, tmp_path / "named", "--address", TLS_ADDRESS))
    assert named == 0
    capsys.readouterr()
    written = json.loads((tmp_path / "named" / "_meta.json").read_text(encoding="utf-8"))
    assert written["provider"] == TLS_ADDRESS


def test_an_address_the_document_does_not_describe_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status = main(split_arguments(RANDOM_DOCUMENT, tmp_path / "tree", "--address", TLS_ADDRESS))

    assert status == 1
    assert f"it describes: {RANDOM_ADDRESS}" in capsys.readouterr().err


def test_a_document_describing_no_provider_asks_for_an_address(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An empty map of providers is well formed, and names none: --address is the remedy."""
    document = {"format_version": "1.0", "provider_schemas": {}}
    path = write_document(tmp_path / "schema.json", document)

    status = main(split_arguments(path, tmp_path / "tree"))

    assert status == 1
    output = capsys.readouterr().err
    assert "describes 0 providers (none)" in output
    assert "name one with --address" in output


@pytest.mark.parametrize(
    ("document", "expected"),
    [
        ({"format_version": "1.0"}, "is missing provider_schemas"),
        ([], "must be an object, got list"),
        ("a string", "must be an object, got str"),
        ({"provider_schemas": []}, "provider_schemas must be an object, got list"),
    ],
    ids=[
        "no provider_schemas key",
        "a list where an object was expected",
        "a string where an object was expected",
        "provider_schemas is not an object",
    ],
)
def test_a_malformed_document_is_reported_as_malformed(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    document: Any,
    expected: str,
) -> None:
    """A document with no map of providers in it cannot be rescued by naming one.

    This used to be reported as "describes 0 providers (none); name one with
    --address", which invited a flag that cannot help: the address would be looked up
    in a map that is not there. The shape is now read with the same readers the
    splitter uses, so the complaint names the malformed part of the document.
    """
    path = write_document(tmp_path / "schema.json", document)

    status = main(split_arguments(path, tmp_path / "tree"))

    assert status == 1
    output = capsys.readouterr().err
    assert expected in output
    assert path in output
    assert "--address" not in output


@pytest.mark.parametrize(
    ("flag", "value", "expected"),
    [
        ("--provider-version", "3.9", "--provider-version: "),
        ("--provider-version", "latest", "--provider-version: "),
        ("--terraform-version", "1.17.x", "--terraform-version: "),
    ],
    ids=["an incomplete version", "a word where a version goes", "a wildcard patch"],
)
def test_a_version_that_is_not_one_names_the_flag_that_carried_it(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    flag: str,
    value: str,
    expected: str,
) -> None:
    arguments = split_arguments(RANDOM_DOCUMENT, tmp_path / "tree")
    arguments[arguments.index(flag) + 1] = value

    status = main(arguments)

    assert status == 1
    assert expected in capsys.readouterr().err
    assert not (tmp_path / "tree").exists()


def test_a_document_that_is_not_there_is_reported(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    absent = tmp_path / "absent.json"

    status = main(split_arguments(str(absent), tmp_path / "tree"))

    assert status == 1
    assert f"cannot read {absent}" in capsys.readouterr().err


def test_a_document_that_is_not_json_is_reported(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "schema.json"
    path.write_text("{not json", encoding="utf-8")

    status = main(split_arguments(str(path), tmp_path / "tree"))

    assert status == 1
    assert f"{path} is not valid JSON" in capsys.readouterr().err


def test_a_section_nothing_here_understands_is_refused_until_it_is_allowed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = {
        "format_version": "1.0",
        "provider_schemas": {
            RANDOM_ADDRESS: {
                "provider": {"version": 0},
                "telepathy_schemas": {"random_hunch": {"version": 0}},
            }
        },
    }
    path = write_document(tmp_path / "schema.json", document)

    refused = main(split_arguments(path, tmp_path / "refused"))
    assert refused == 1
    assert "unrecognized section" in capsys.readouterr().err

    allowed = main(split_arguments(path, tmp_path / "allowed", "--allow-new-sections"))
    assert allowed == 0
    assert "sections provider, telepathy_schemas" in capsys.readouterr().out
    assert (tmp_path / "allowed/telepathy_schemas/random_hunch.json").is_file()


def test_a_hostile_object_name_is_refused_before_anything_is_written(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Object names come from provider code, so they are validated, not trusted."""
    document = {
        "format_version": "1.0",
        "provider_schemas": {RANDOM_ADDRESS: {"resource_schemas": {"../escape": {"version": 0}}}},
    }
    path = write_document(tmp_path / "schema.json", document)
    out = tmp_path / "tree"

    status = main(split_arguments(path, out))

    assert status == 1
    assert "not a plain file name" in capsys.readouterr().err
    # Names are validated before the destination is even created, so a refused split
    # leaves no directory behind at all.
    assert not out.exists()


def test_splitting_twice_into_one_directory_warns_and_still_succeeds(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The help text says the destination should be absent or empty; this is it saying so.

    The exit status is deliberately unchanged. Nothing is wrong with the tree that
    was just written, and a run that was already doing this must not start failing.
    """
    out = tmp_path / "tree"

    first = main(split_arguments(RANDOM_DOCUMENT, out))
    assert first == 0
    assert "warning: " not in capsys.readouterr().out

    second = main(split_arguments(RANDOM_DOCUMENT, out))
    lines = capsys.readouterr().out.splitlines()

    assert second == 0
    warnings = [line for line in lines if line.startswith("  warning: ")]
    assert len(warnings) == 1, lines
    assert "was not empty" in warnings[0]
    assert str(out) in warnings[0]


def test_the_populated_destination_warning_is_painted_as_a_warning(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """It goes through the one palette role every ``warning:`` line in this tool uses."""
    out = tmp_path / "tree"
    assert main(split_arguments(RANDOM_DOCUMENT, out)) == 0
    capsys.readouterr()

    assert main(split_arguments(RANDOM_DOCUMENT, out, "--color", "always")) == 0

    lines = capsys.readouterr().out.splitlines()
    warnings = [line for line in lines if "was not empty" in line]
    assert warnings, lines
    assert all(line.startswith("  \033[33mwarning: ") for line in warnings), warnings
