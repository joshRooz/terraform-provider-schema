"""The strict readers every untrusted document goes through.

Three kinds of JSON arrive from outside this repository — the manifest, the schema
document and the registry's metadata — and all three are read through these. What is
worth pinning is not that they refuse nonsense but *what they say when they do*: the
location and the offending value are the whole reason these exist rather than
``document["key"]``, and an error that names neither is the failure this module was
written to prevent.
"""

from __future__ import annotations

import pytest

from tfschema.errors import TfschemaError
from tfschema.jsonread import (
    DocumentError,
    read_int,
    read_list,
    read_mapping,
    read_sequence,
    read_string,
    reject_duplicates,
    require_mapping,
)


def test_a_document_error_is_both_a_tool_error_and_a_value_error() -> None:
    """Which is what lets the command line report it and a caller catch it as either."""
    assert issubclass(DocumentError, TfschemaError)
    assert issubclass(DocumentError, ValueError)


def test_a_mapping_of_data_keys_is_returned_unchanged() -> None:
    """A schema section is keyed by resource name, so its keys cannot be checked."""
    value = {"random_pet": {"version": 0}, "random_id": {"version": 1}}
    assert require_mapping(value, "resource_schemas") == value


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ([], "resource_schemas must be an object, got list"),
        ("{}", "resource_schemas must be an object, got str"),
        (None, "resource_schemas must be an object, got NoneType"),
        (7, "resource_schemas must be an object, got int"),
    ],
    ids=["a list", "a string", "null", "a number"],
)
def test_what_is_not_a_mapping_is_named_by_its_type(value: object, expected: str) -> None:
    with pytest.raises(DocumentError) as error:
        require_mapping(value, "resource_schemas")
    assert str(error.value) == expected


def test_a_known_schema_accepts_exactly_the_keys_it_knows() -> None:
    value = {"version": "1.0", "platforms": []}
    assert read_mapping(value, "versions[0]", required={"version"}, optional={"platforms"}) == value


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ({}, "versions[0] is missing version"),
        ({"platforms": []}, "versions[0] is missing version"),
        (
            {"version": "1.0", "protocols": []},
            "versions[0] has unknown key(s) protocols; allowed: platforms, version",
        ),
        (
            {"version": "1.0", "b": 1, "a": 2},
            "versions[0] has unknown key(s) a, b; allowed: platforms, version",
        ),
        ([], "versions[0] must be an object, got list"),
    ],
    ids=[
        "nothing at all",
        "the required key is absent",
        "an unknown key lists what is allowed",
        "several unknown keys are sorted",
        "not an object",
    ],
)
def test_an_unexpected_shape_names_the_location_and_the_remedy(
    value: object, expected: str
) -> None:
    """Rejecting unknown keys is how a renamed upstream field fails loudly."""
    with pytest.raises(DocumentError) as error:
        read_mapping(value, "versions[0]", required={"version"}, optional={"platforms"})
    assert str(error.value) == expected


def test_a_missing_required_key_is_reported_before_an_unknown_one() -> None:
    with pytest.raises(DocumentError, match="is missing version"):
        read_mapping({"nonsense": 1}, "versions[0]", required={"version"})


@pytest.mark.parametrize(
    ("value", "expected"),
    [("registry.terraform.io", "registry.terraform.io"), ("  1.17.2 \n", "1.17.2")],
    ids=["a plain string", "surrounding whitespace is stripped"],
)
def test_a_string_is_read_stripped(value: str, expected: str) -> None:
    assert read_string({"host": value}, "host", "defaults") == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("", "defaults.host must be a non-empty string, got ''"),
        ("   ", "defaults.host must be a non-empty string, got '   '"),
        (None, "defaults.host must be a non-empty string, got None"),
        (1, "defaults.host must be a non-empty string, got 1"),
        (True, "defaults.host must be a non-empty string, got True"),
        (["a"], "defaults.host must be a non-empty string, got ['a']"),
    ],
    ids=["empty", "whitespace only", "null", "a number", "a boolean", "a list"],
)
def test_what_is_not_a_usable_string_quotes_the_value_it_found(
    value: object, expected: str
) -> None:
    with pytest.raises(DocumentError) as error:
        read_string({"host": value}, "host", "defaults")
    assert str(error.value) == expected


def test_an_absent_key_is_located_rather_than_raised_bare() -> None:
    """The key's presence is the caller's job, and getting it wrong is still located.

    ``read_mapping`` is what checks a document and these readers are only ever
    reached afterward, so an absent key here is a programming error rather than
    malformed input. It is reported the way everything else in this module is
    reported all the same: a bare ``KeyError`` out of the module that exists to stop
    them names neither the location nor the key, which is the failure it was written
    to prevent — whoever caused it.
    """
    for read in (read_string, read_int, read_sequence):
        with pytest.raises(DocumentError) as error:
            read({}, "host", "defaults")
        assert str(error.value) == "defaults is missing host"


@pytest.mark.parametrize(
    ("value", "expected"), [(1, 1), (0, 0), (-3, -3)], ids=["one", "zero", "negative"]
)
def test_an_integer_is_read_as_itself(value: int, expected: int) -> None:
    assert read_int({"layout_version": value}, "layout_version", "manifest") == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (True, "manifest.layout_version must be an integer, got True"),
        (False, "manifest.layout_version must be an integer, got False"),
        (1.0, "manifest.layout_version must be an integer, got 1.0"),
        ("1", "manifest.layout_version must be an integer, got '1'"),
        (None, "manifest.layout_version must be an integer, got None"),
    ],
    ids=["true", "false", "a float", "a numeric string", "null"],
)
def test_a_boolean_is_not_an_integer_however_python_feels_about_it(
    value: object, expected: str
) -> None:
    with pytest.raises(DocumentError) as error:
        read_int({"layout_version": value}, "layout_version", "manifest")
    assert str(error.value) == expected


@pytest.mark.parametrize(
    "value", [[], [1, 2], ["a"], (1, 2)], ids=["empty", "numbers", "strings", "a tuple"]
)
def test_any_sequence_but_a_string_is_a_list(value: object) -> None:
    assert read_list(value, "lenses") == value


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1.17.2", "lenses must be a list, got str"),
        ({"a": 1}, "lenses must be a list, got dict"),
        (None, "lenses must be a list, got NoneType"),
        (1, "lenses must be a list, got int"),
    ],
    ids=["a string is not a list of characters", "an object", "null", "a number"],
)
def test_what_is_not_a_list_is_named_by_its_type(value: object, expected: str) -> None:
    with pytest.raises(DocumentError) as error:
        read_list(value, "lenses")
    assert str(error.value) == expected


def test_a_sequence_under_a_key_is_located_by_that_key() -> None:
    assert read_sequence({"lenses": [1]}, "lenses", "terraform") == [1]

    with pytest.raises(DocumentError) as error:
        read_sequence({"lenses": "1.17.2"}, "lenses", "terraform")
    assert str(error.value) == "terraform.lenses must be a list, got str"


@pytest.mark.parametrize(
    "values", [[], ["1.17.2"], ["1.17.2", "1.7.5"]], ids=["none", "one", "two distinct"]
)
def test_declarations_without_repetition_are_accepted(values: list[object]) -> None:
    # Returning nothing is the contract: raising is the only thing it does.
    reject_duplicates(values, "terraform.lenses", "lens")


def test_a_repeated_declaration_names_the_value_and_the_noun() -> None:
    """De-duplicating silently would hide an edit that did not do what it meant to."""
    with pytest.raises(DocumentError) as error:
        reject_duplicates(["1.17.2", "1.7.5", "1.17.2"], "terraform.lenses", "lens")
    assert str(error.value) == "terraform.lenses declares the lens 1.17.2 twice"


def test_the_first_repetition_is_the_one_reported() -> None:
    with pytest.raises(DocumentError, match="declares the provider a twice"):
        reject_duplicates(["a", "b", "a", "b"], "providers", "provider")
