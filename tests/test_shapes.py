"""The declaration of Terraform's document, and the check that it is still current."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tfschema.shapes import (
    SECTION_SHAPES,
    SHAPES,
    SINGULAR_SECTIONS,
    Holding,
    Shape,
    unknown,
)

FIXTURES = Path(__file__).parent / "fixtures"
ADDRESS = "registry.terraform.io/hashicorp/azurerm"


def document(sections: dict[str, object]) -> dict[str, object]:
    return {"format_version": "1.0", "provider_schemas": {ADDRESS: sections}}


def test_every_shape_is_reachable_by_the_name_its_children_use() -> None:
    """A child naming a shape that does not exist would fail only when walked."""
    for shape in SHAPES.values():
        for holding, child in shape.children.values():
            assert child in SHAPES, f"{shape.name} holds an undeclared shape {child!r}"
            assert isinstance(holding, Holding)


def test_every_child_field_has_a_disposition() -> None:
    """A field can hold other objects and still need saying what becomes of it."""
    for shape in SHAPES.values():
        for name in shape.children:
            assert name in shape.known, f"{shape.name}.{name} holds objects but is undeclared"


def test_no_field_is_both_compared_and_ignored() -> None:
    for shape in SHAPES.values():
        assert not shape.compared & frozenset(shape.ignored), shape.name


def test_every_ignored_field_states_a_reason() -> None:
    """The reason is the point: an omission with one is a decision, without one a bug."""
    for shape in SHAPES.values():
        for name, reason in shape.ignored.items():
            assert reason.strip(), f"{shape.name}.{name} is ignored for no stated reason"


def test_every_section_names_a_declared_shape() -> None:
    for section, name in SECTION_SHAPES.items():
        assert name in SHAPES, f"{section} names an undeclared shape {name!r}"
    assert frozenset(SECTION_SHAPES) >= SINGULAR_SECTIONS


@pytest.mark.parametrize("fixture", sorted(FIXTURES.glob("*.json")), ids=lambda path: path.name)
def test_real_documents_carry_no_undeclared_field(fixture: Path) -> None:
    """The captured documents are the evidence that the declaration is still current."""
    assert unknown(json.loads(fixture.read_text(encoding="utf-8"))) == ()


def test_an_undeclared_section_is_reported() -> None:
    found = unknown(document({"wonder_schemas": {"a": {"version": 0}}}))
    assert found == ("provider_schemas.wonder_schemas",)


def test_an_undeclared_field_is_reported_by_shape_and_name() -> None:
    schema = {"version": 0, "block": {"attributes": {"name": {"type": "string", "glows": True}}}}
    assert unknown(document({"resource_schemas": {"a": schema}})) == ("attribute.glows",)


def test_an_undeclared_field_is_found_however_deeply_it_is_nested() -> None:
    """A field in the tenth level of a nested type is as silent as one in the first."""
    leaf = {"type": "string", "glows": True}
    inner: dict[str, object] = {
        "nested_type": {"nesting_mode": "single", "attributes": {"leaf": leaf}}
    }
    for _ in range(9):
        inner = {"nested_type": {"nesting_mode": "list", "attributes": {"deeper": inner}}}
    schema = {"version": 0, "block": {"attributes": {"top": inner}}}
    assert unknown(document({"resource_schemas": {"a": schema}})) == ("attribute.glows",)


def test_the_singular_provider_section_is_walked_as_one_schema() -> None:
    """The provider holds a schema, not a map of them, so it is read differently."""
    provider = {"version": 0, "block": {"attributes": {"tenant": {"type": "string", "odd": 1}}}}
    assert unknown(document({"provider": provider})) == ("attribute.odd",)


def test_a_function_signature_is_walked_through_its_parameters() -> None:
    signature = {
        "description": "Parses an ARM ID",
        "summary": "parse",
        "return_type": "string",
        "parameters": [{"name": "id", "type": "string", "surprising": True}],
    }
    assert unknown(document({"functions": {"parse": signature}})) == ("parameter.surprising",)


def test_an_identity_attribute_is_a_smaller_shape_than_an_attribute() -> None:
    """An identity attribute carries no flags beyond the import pair and no nesting."""
    identity = {"version": 0, "attributes": {"name": {"type": "string", "sensitive": True}}}
    found = unknown(document({"resource_identity_schemas": {"a": identity}}))
    assert found == ("identity_attribute.sensitive",)


def test_a_state_store_is_read_as_an_ordinary_schema() -> None:
    """Declared from Terraform's serializer, so the first provider to ship one works."""
    store = {"version": 0, "block": {"attributes": {"container": {"type": "string"}}}}
    assert unknown(document({"state_store_schemas": {"azurerm_blob": store}})) == ()


def test_several_undeclared_fields_are_reported_once_each() -> None:
    """Aggregated by shape and field: one line however many objects carry it."""
    attributes = {f"a{index}": {"type": "string", "glows": True} for index in range(5)}
    schema = {"version": 0, "block": {"attributes": attributes, "sparkles": True}}
    found = unknown(document({"resource_schemas": {"a": schema, "b": schema}}))
    assert found == ("attribute.glows", "block.sparkles")


def test_known_is_the_whole_declared_field_set() -> None:
    shape = Shape(
        name="example",
        compared=frozenset({"here"}),
        ignored={"there": "because"},
    )
    assert shape.known == frozenset({"here", "there"})
    assert shape.children == {}
