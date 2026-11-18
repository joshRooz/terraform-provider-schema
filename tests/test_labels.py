"""How a type is written in a row: the shape, not the whole expression."""

from __future__ import annotations

import pytest

from tfschema.labels import attribute_type, nested_label, object_fields, type_label


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("string", "string"),
        (["list", "string"], "list(string)"),
        (["set", ["list", "number"]], "set(list(number))"),
        (["map", "bool"], "map(bool)"),
        (["object", {"a": "string"}], "object"),
        (["list", ["object", {"a": "string"}]], "list(object)"),
        (None, ""),
    ],
)
def test_type_labels_stop_at_object_fields(expression: object, expected: str) -> None:
    assert type_label(expression) == expected


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        (["object", {"a": "string"}], {"a": "string"}),
        (["list", ["object", {"a": "string"}]], {"a": "string"}),
        (["set", ["list", ["object", {"a": "string"}]]], {"a": "string"}),
        ("string", None),
        (["list", "string"], None),
        (["object"], None),
    ],
)
def test_object_fields_are_found_through_wrappers(
    expression: object, expected: dict[str, str] | None
) -> None:
    assert object_fields(expression) == expected


@pytest.mark.parametrize(
    ("nesting", "expected"),
    [
        ("single", "object"),
        ("list", "list(object)"),
        ("set", "set(object)"),
        ("map", "map(object)"),
        ("invalid", "invalid"),
        ("", ""),
    ],
)
def test_a_nested_attribute_is_labelled_the_way_terraform_types_it(
    nesting: str, expected: str
) -> None:
    """Terraform's own Object.specType: the object itself, or a collection of it."""
    assert nested_label({"nested_type": {"nesting_mode": nesting, "attributes": {}}}) == expected


def test_an_attribute_with_no_nested_type_has_no_nested_label() -> None:
    """None rather than empty: there is a type expression to read instead."""
    assert nested_label({"type": "string"}) is None


def test_an_attribute_is_typed_from_whichever_field_it_uses() -> None:
    """The two are mutually exclusive, and a reader should not have to know which."""
    assert attribute_type({"type": ["list", "string"]}) == "list(string)"
    assert attribute_type({"nested_type": {"nesting_mode": "list", "attributes": {}}}) == (
        "list(object)"
    )
    assert attribute_type({}) == ""
