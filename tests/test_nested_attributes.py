"""Comparing the attributes nested inside an attribute.

A provider served over plugin protocol 6 can declare its whole structure this way
instead of using blocks, and the ones that do declare most of it this way: 59% of
awscc's attribute surface and 63% of cloudflare's. A provider served over protocol 5
cannot express any of it, which is why the last test here matters as much as the rest.
"""

from __future__ import annotations

from .conftest import block, document, nested, resource, rows


def test_a_nested_attribute_carries_the_type_terraform_gives_it() -> None:
    """Terraform's own specType: the object for single nesting, a collection otherwise."""
    before = document(resource_schemas={"a": resource()})
    after = document(
        resource_schemas={
            "a": resource(
                one=nested("single", x={"type": "string"}),
                many=nested("list", x={"type": "string"}),
                unique=nested("set", x={"type": "string"}),
                keyed=nested("map", x={"type": "string"}),
            )
        }
    )

    assert rows(before, after) == [
        ("resource_schemas", "a", "keyed", "attribute_added", "->map(object)"),
        ("resource_schemas", "a", "many", "attribute_added", "->list(object)"),
        ("resource_schemas", "a", "one", "attribute_added", "->object"),
        ("resource_schemas", "a", "unique", "attribute_added", "->set(object)"),
    ]


def test_a_change_of_nesting_reads_as_the_type_change_it_is() -> None:
    """A consumer rewrites [{...}] as {...}, which is what a type change means."""
    before = document(resource_schemas={"a": resource(x=nested("list", y={"type": "string"}))})
    after = document(resource_schemas={"a": resource(x=nested("single", y={"type": "string"}))})

    assert rows(before, after) == [
        ("resource_schemas", "a", "x", "type_changed", "list(object)->object")
    ]


def test_inside_a_nested_attribute_the_flags_are_reported_as_anywhere_else() -> None:
    """The reason to look inside at all: a nested field becoming mandatory."""
    before = document(
        resource_schemas={"a": resource(x=nested("list", y={"type": "string", "optional": True}))}
    )
    after = document(
        resource_schemas={"a": resource(x=nested("list", y={"type": "string", "required": True}))}
    )

    assert rows(before, after) == [
        ("resource_schemas", "a", "x.y", "optional_cleared", "->"),
        ("resource_schemas", "a", "x.y", "required_set", "->"),
    ]


def test_a_nested_attribute_is_walked_to_any_depth() -> None:
    """awscc nests ten levels deep, so the walk cannot stop at one."""
    before = document(
        resource_schemas={"a": resource(x=nested("single", y=nested("list", z={"type": "string"})))}
    )
    after = document(
        resource_schemas={
            "a": resource(
                x=nested("single", y=nested("list", z={"type": "bool"}, extra={"type": "number"}))
            )
        }
    )

    assert rows(before, after) == [
        ("resource_schemas", "a", "x.y.extra", "attribute_added", "->number"),
        ("resource_schemas", "a", "x.y.z", "type_changed", "string->bool"),
    ]


def test_a_block_becoming_a_nested_attribute_reads_as_both_halves() -> None:
    """The protocol 5 to 6 migration cloudflare made for 61 arguments."""
    as_block = {
        "version": 0,
        "block": {"block_types": {"thing": block("list", x={"type": "string"})}},
    }
    as_attribute = {
        "version": 0,
        "block": {"attributes": {"thing": nested("list", x={"type": "string"})}},
    }
    before = document(resource_schemas={"a": as_block})
    after = document(resource_schemas={"a": as_attribute})

    assert rows(before, after) == [
        ("resource_schemas", "a", "thing", "attribute_added", "->list(object)"),
        ("resource_schemas", "a", "thing", "block_removed", "list->"),
    ]


def test_an_object_typed_attribute_is_unaffected_by_the_nested_walk() -> None:
    """The protocol 5 path has to be untouched: aws and azurerm declare no nested type."""
    before = document(
        resource_schemas={"a": resource(x={"type": ["list", ["object", {"y": "string"}]]})}
    )
    after = document(
        resource_schemas={"a": resource(x={"type": ["set", ["object", {"y": "bool"}]]})}
    )

    assert rows(before, after) == [
        ("resource_schemas", "a", "x", "type_changed", "list(object)->set(object)"),
        ("resource_schemas", "a", "x.y", "type_changed", "string->bool"),
    ]


def test_a_nested_type_with_no_nesting_mode_is_not_invented() -> None:
    """A malformed container reports an empty shape rather than a guessed one."""
    before = document(resource_schemas={"a": resource()})
    after = document(resource_schemas={"a": resource(x={"nested_type": {"attributes": {}}})})

    assert rows(before, after) == [("resource_schemas", "a", "x", "attribute_added", "->")]
