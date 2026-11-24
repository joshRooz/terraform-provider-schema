"""Comparing resource identities: what an import has to name, and what it must supply."""

from __future__ import annotations

from typing import Any

from .conftest import document, rows


def identity(**attributes: Any) -> dict[str, Any]:
    return {"version": 0, "attributes": attributes}


def test_an_identity_field_is_reported_with_the_type_an_import_must_supply() -> None:
    before = document(resource_identity_schemas={"a": identity(name={"type": "string"})})
    after = document(
        resource_identity_schemas={
            "a": identity(name={"type": "string"}, subscription_id={"type": "string"})
        }
    )

    assert rows(before, after) == [
        (
            "resource_identity_schemas",
            "a",
            "subscription_id",
            "attribute_added",
            "->string",
        )
    ]


def test_an_identity_field_becoming_mandatory_to_import_is_its_own_fact() -> None:
    """Not required_set: what it governs is import, not configuration."""
    before = document(
        resource_identity_schemas={
            "a": identity(name={"type": "string", "optional_for_import": True})
        }
    )
    after = document(
        resource_identity_schemas={
            "a": identity(name={"type": "string", "required_for_import": True})
        }
    )

    assert rows(before, after) == [
        ("resource_identity_schemas", "a", "name", "optional_for_import_cleared", "->"),
        ("resource_identity_schemas", "a", "name", "required_for_import_set", "->"),
    ]


def test_an_identity_field_can_change_type() -> None:
    """aws declares identity fields of string, number and bool."""
    before = document(resource_identity_schemas={"a": identity(port={"type": "string"})})
    after = document(resource_identity_schemas={"a": identity(port={"type": "number"})})

    assert rows(before, after) == [
        ("resource_identity_schemas", "a", "port", "type_changed", "string->number")
    ]


def test_an_identity_schema_is_versioned_separately_from_its_resource() -> None:
    """Terraform versions a resource's identity on its own, and aws has bumped twelve."""
    before = document(resource_identity_schemas={"a": {"version": 0, "attributes": {}}})
    after = document(resource_identity_schemas={"a": {"version": 1, "attributes": {}}})

    assert rows(before, after) == [
        ("resource_identity_schemas", "a", "", "schema_version_changed", "0->1")
    ]
