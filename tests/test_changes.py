"""What counts as a change, and what deliberately does not."""

from __future__ import annotations

from typing import Any

import pytest

from tfschema.changes import compare, object_fields, type_label
from tfschema.rows import CHANGES, Context, RowError, Target
from tfschema.semver import Version

from .conftest import RANDOM_ADDRESS, load_fixture

CONTEXT = Context(
    lens="1.17",
    provider="hashicorp/random",
    to_version=Version.parse("3.9.1"),
    from_version=Version.parse("3.8.0"),
)


def document(**sections: Any) -> dict[str, Any]:
    return {"format_version": "1.0", "provider_schemas": {RANDOM_ADDRESS: sections}}


def resource(**attributes: Any) -> dict[str, Any]:
    return {"version": 0, "block": {"attributes": attributes}}


def rows(before: object, after: object) -> list[tuple[str, str, str, str, str]]:
    """Each row reduced to what a reader cares about."""
    return [
        (row.section, row.name, row.path, row.change, f"{row.before}->{row.after}")
        for row in compare(before, after, CONTEXT)
    ]


def test_two_identical_documents_produce_no_rows() -> None:
    before = document(resource_schemas={"a": resource(name={"type": "string"})})
    assert compare(before, before, CONTEXT) == ()


def test_objects_added_and_removed() -> None:
    before = document(resource_schemas={"kept": resource(), "gone": resource()})
    after = document(resource_schemas={"kept": resource(), "new": resource()})

    assert rows(before, after) == [
        ("resource_schemas", "gone", "", "object_removed", "->"),
        ("resource_schemas", "new", "", "object_added", "->"),
    ]


def test_a_removed_object_is_one_row_not_one_per_attribute() -> None:
    before = document(
        resource_schemas={"gone": resource(a={"type": "string"}, b={"type": "string"})}
    )
    after = document(resource_schemas={})

    assert rows(before, after) == [("resource_schemas", "gone", "", "object_removed", "->")]


def test_attributes_added_and_removed_carry_their_type() -> None:
    """ "Added as what?" is the next question, and a row that answers it saves a patch."""
    before = document(
        resource_schemas={"a": resource(kept={"type": "string"}, gone={"type": "bool"})}
    )
    after = document(
        resource_schemas={"a": resource(kept={"type": "string"}, new={"type": ["list", "string"]})}
    )

    assert rows(before, after) == [
        ("resource_schemas", "a", "gone", "attribute_removed", "bool->"),
        ("resource_schemas", "a", "new", "attribute_added", "->list(string)"),
    ]


@pytest.mark.parametrize(
    "flag", ["required", "optional", "computed", "sensitive", "write_only", "deprecated"]
)
def test_every_boolean_flag_is_tracked_both_ways(flag: str) -> None:
    """These are the facts a module or a policy actually depends on."""
    without = document(resource_schemas={"a": resource(x={"type": "string"})})
    with_flag = document(resource_schemas={"a": resource(x={"type": "string", flag: True})})

    assert rows(without, with_flag) == [("resource_schemas", "a", "x", f"{flag}_set", "->")]
    assert rows(with_flag, without) == [("resource_schemas", "a", "x", f"{flag}_cleared", "->")]


def test_descriptions_are_deliberately_ignored() -> None:
    """Prose dominates the row count and changes nothing about a module or a policy."""
    before = document(resource_schemas={"a": resource(x={"type": "string", "description": "one"})})
    after = document(
        resource_schemas={
            "a": resource(x={"type": "string", "description": "two", "description_kind": "plain"})
        }
    )

    assert rows(before, after) == []


def test_a_deprecation_message_is_recorded_because_it_is_actionable() -> None:
    before = document(resource_schemas={"a": resource(x={"type": "string"})})
    after = document(
        resource_schemas={"a": resource(x={"type": "string", "deprecation_message": "use y"})}
    )

    assert rows(before, after) == [
        ("resource_schemas", "a", "x", "deprecation_message_changed", "->use y")
    ]


def test_a_type_change_records_the_shape() -> None:
    before = document(resource_schemas={"a": resource(x={"type": ["list", "string"]})})
    after = document(resource_schemas={"a": resource(x={"type": ["set", "string"]})})

    assert rows(before, after) == [
        ("resource_schemas", "a", "x", "type_changed", "list(string)->set(string)")
    ]


def test_an_object_typed_attribute_is_decomposed_field_by_field() -> None:
    """Without this a single row carries the whole nested type and says nothing.

    Measured on AzureRM 3 to 4: before decomposition the widest row carried 8
    kilobytes of type expression; after it, the same change reads as precise paths.
    """
    before = document(
        resource_schemas={
            "a": resource(
                site_config={
                    "computed": True,
                    "type": [
                        "list",
                        ["object", {"auto_heal_enabled": "bool", "docker_image": "string"}],
                    ],
                }
            )
        }
    )
    after = document(
        resource_schemas={
            "a": resource(
                site_config={
                    "computed": True,
                    "type": ["set", ["object", {"docker_image": ["list", "string"]}]],
                }
            )
        }
    )

    assert rows(before, after) == [
        ("resource_schemas", "a", "site_config", "type_changed", "list(object)->set(object)"),
        (
            "resource_schemas",
            "a",
            "site_config.auto_heal_enabled",
            "attribute_removed",
            "bool->",
        ),
        (
            "resource_schemas",
            "a",
            "site_config.docker_image",
            "type_changed",
            "string->list(string)",
        ),
    ]


def test_object_fields_are_decomposed_recursively() -> None:
    nested = {"trigger": ["object", {"status_code": ["list", ["object", {"path": "string"}]]}]}
    before = document(resource_schemas={"a": resource(x={"type": ["object", nested]})})
    after = document(
        resource_schemas={
            "a": resource(
                x={
                    "type": [
                        "object",
                        {"trigger": ["object", {"status_code": ["set", ["object", {}]]}]},
                    ]
                }
            )
        }
    )

    assert rows(before, after) == [
        (
            "resource_schemas",
            "a",
            "x.trigger.status_code",
            "type_changed",
            "list(object)->set(object)",
        ),
        ("resource_schemas", "a", "x.trigger.status_code.path", "attribute_removed", "string->"),
    ]


def block(nesting: str = "list", **inner: Any) -> dict[str, Any]:
    return {"nesting_mode": nesting, "block": {"attributes": inner}}


def test_blocks_are_walked_and_their_bounds_tracked() -> None:
    before = document(
        resource_schemas={
            "a": {
                "version": 0,
                "block": {
                    "block_types": {
                        "kept": {**block("list", inner={"type": "string"}), "max_items": 1},
                        "gone": block(),
                    }
                },
            }
        }
    )
    after = document(
        resource_schemas={
            "a": {
                "version": 0,
                "block": {
                    "block_types": {
                        "kept": {
                            **block("set", inner={"type": "string", "required": True}),
                            "max_items": 2,
                            "min_items": 1,
                        },
                        "new": block(),
                    }
                },
            }
        }
    )

    assert rows(before, after) == [
        ("resource_schemas", "a", "gone", "block_removed", "list->"),
        ("resource_schemas", "a", "kept", "max_items_changed", "1->2"),
        ("resource_schemas", "a", "kept", "min_items_changed", "->1"),
        ("resource_schemas", "a", "kept", "nesting_changed", "list->set"),
        ("resource_schemas", "a", "kept.inner", "required_set", "->"),
        ("resource_schemas", "a", "new", "block_added", "->list"),
    ]


def test_the_provider_schema_itself_is_compared() -> None:
    """`provider.subscription_id` becoming mandatory is exactly this row."""
    before = document(provider=resource(subscription_id={"type": "string", "optional": True}))
    after = document(provider=resource(subscription_id={"type": "string", "required": True}))

    assert rows(before, after) == [
        ("provider", "provider", "subscription_id", "optional_cleared", "->"),
        ("provider", "provider", "subscription_id", "required_set", "->"),
    ]


def test_real_releases_produce_real_findings() -> None:
    """random 3.8.0 to 3.9.1: a new ephemeral resource and two deprecation messages."""
    produced = rows(load_fixture("random-3.8.0.json"), load_fixture("random-3.9.1.json"))

    assert ("ephemeral_resource_schemas", "random_bytes", "", "object_added", "->") in produced
    assert sum(1 for row in produced if row[3] == "deprecation_message_changed") == 2
    assert all(row[3] in CHANGES for row in produced)


def test_rows_come_back_in_canonical_order() -> None:
    before = document(resource_schemas={"b": resource(), "a": resource()})
    after = document(resource_schemas={})

    produced = compare(before, after, CONTEXT)

    assert [row.sort_key for row in produced] == sorted(row.sort_key for row in produced)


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


def test_a_document_with_more_than_one_provider_is_refused() -> None:
    both = {"format_version": "1.0", "provider_schemas": {"a": {}, "b": {}}}

    with pytest.raises(RowError, match="exactly one provider"):
        compare(both, both, CONTEXT)


def test_a_block_that_arrives_or_leaves_reports_how_it_nested() -> None:
    """The same fact ``nesting_changed`` reports, so the shape is never silent.

    ``single`` is written once, ``list`` and ``set`` are repeated, ``map`` is
    labeled, and a module author has to know which before writing anything.
    """
    before = document(
        resource_schemas={"a": {"version": 0, "block": {"block_types": {"gone": block("single")}}}}
    )
    after = document(
        resource_schemas={"a": {"version": 0, "block": {"block_types": {"new": block("map")}}}}
    )

    assert rows(before, after) == [
        ("resource_schemas", "a", "gone", "block_removed", "single->"),
        ("resource_schemas", "a", "new", "block_added", "->map"),
    ]


def test_a_renamed_block_reads_as_two_rows_with_one_shape() -> None:
    """Measured: azurerm 4.0.0 renames `scale` to `sku` on a cognitive deployment."""
    before = document(
        resource_schemas={"a": {"version": 0, "block": {"block_types": {"scale": block("list")}}}}
    )
    after = document(
        resource_schemas={"a": {"version": 0, "block": {"block_types": {"sku": block("list")}}}}
    )

    assert rows(before, after) == [
        ("resource_schemas", "a", "scale", "block_removed", "list->"),
        ("resource_schemas", "a", "sku", "block_added", "->list"),
    ]


def test_a_block_with_no_nesting_mode_is_not_invented() -> None:
    """A malformed schema reports an empty shape rather than a guessed one."""
    before = document(
        resource_schemas={"a": {"version": 0, "block": {"block_types": {"odd": {"block": {}}}}}}
    )
    after = document(resource_schemas={"a": {"version": 0, "block": {"block_types": {}}}})

    assert rows(before, after) == [("resource_schemas", "a", "odd", "block_removed", "->")]


def test_a_deprecated_object_is_reported_against_the_object_itself() -> None:
    """The headline fact of many releases: this whole resource is on the way out."""
    deprecated = resource(name={"type": "string"})
    deprecated["block"].update({"deprecated": True, "deprecation_message": "use b"})
    before = document(resource_schemas={"a": resource(name={"type": "string"})})
    after = document(resource_schemas={"a": deprecated})

    assert rows(before, after) == [
        ("resource_schemas", "a", "", "deprecated_set", "->"),
        ("resource_schemas", "a", "", "deprecation_message_changed", "->use b"),
    ]
    assert {reported.target for reported in compare(before, after, CONTEXT)} == {Target.OBJECT}


def test_a_deprecated_block_is_reported_against_that_block() -> None:
    """The same two fields one level in, which is where aws declares two dozen."""
    kept = {"nesting_mode": "list", "block": {"attributes": {}}}
    gone = {"nesting_mode": "list", "block": {"attributes": {}, "deprecated": True}}
    before = document(resource_schemas={"a": {"version": 0, "block": {"block_types": {"b": kept}}}})
    after = document(resource_schemas={"a": {"version": 0, "block": {"block_types": {"b": gone}}}})

    reported = compare(before, after, CONTEXT)
    assert [(one.path, one.change, one.target) for one in reported] == [
        ("b", "deprecated_set", Target.BLOCK)
    ]


def nested(mode: str = "single", **attributes: Any) -> dict[str, Any]:
    """An attribute that nests a structural object, as protocol 6 expresses it."""
    return {"nested_type": {"nesting_mode": mode, "attributes": attributes}}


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


def test_a_schema_version_bump_is_reported_against_the_object() -> None:
    """Terraform upgrades stored state to it, and refuses the older provider after."""
    before = document(resource_schemas={"a": resource(name={"type": "string"})})
    after = document(resource_schemas={"a": {"version": 1, "block": {"attributes": {}}}})

    assert rows(before, after) == [
        ("resource_schemas", "a", "", "schema_version_changed", "0->1"),
        ("resource_schemas", "a", "name", "attribute_removed", "string->"),
    ]


def test_a_schema_version_bump_is_the_whole_change_when_nothing_else_moves() -> None:
    """22 azurerm resources bumped only this, which left them out of the report."""
    before = document(resource_schemas={"a": {"version": 0, "block": {"attributes": {}}}})
    after = document(resource_schemas={"a": {"version": 1, "block": {"attributes": {}}}})

    reported = compare(before, after, CONTEXT)
    assert [(one.path, one.change, one.before, one.after, one.target) for one in reported] == [
        ("", "schema_version_changed", "0", "1", Target.OBJECT)
    ]


def function(*types: str, returns: str = "string", **extra: Any) -> dict[str, Any]:
    return {
        "description": "does a thing",
        "summary": "thing",
        "parameters": [{"name": f"p{index}", "type": kind} for index, kind in enumerate(types)],
        "return_type": returns,
        **extra,
    }


def test_a_signature_change_is_one_row_carrying_the_call_shape() -> None:
    """A caller's contract is the whole signature, and a patch has the rest."""
    before = document(functions={"f": function("string")})
    after = document(functions={"f": function("string", "bool")})

    assert rows(before, after) == [
        ("functions", "f", "", "signature_changed", "(string) -> string->(string, bool) -> string")
    ]


def test_a_return_type_change_is_reported() -> None:
    before = document(functions={"f": function("string", returns="string")})
    after = document(functions={"f": function("string", returns="object")})

    reported = compare(before, after, CONTEXT)
    assert [(one.change, one.before, one.after, one.target) for one in reported] == [
        ("signature_changed", "(string) -> string", "(string) -> object", Target.OBJECT)
    ]


def test_a_variadic_tail_is_marked_the_way_terraform_marks_it() -> None:
    before = document(functions={"f": function("string")})
    after = document(
        functions={"f": function("string", variadic_parameter={"name": "rest", "type": "number"})}
    )

    reported = compare(before, after, CONTEXT)
    assert [one.after for one in reported] == ["(string, number...) -> string"]


def test_renaming_a_parameter_is_not_a_change_because_calls_are_positional() -> None:
    """The name is documentation; a caller cannot pass arguments by it."""
    before = document(functions={"f": function("string")})
    after = document(functions={"f": function("string")})
    after["provider_schemas"][RANDOM_ADDRESS]["functions"]["f"]["parameters"][0]["name"] = "other"

    assert rows(before, after) == []


def test_a_functions_prose_is_ignored_like_any_other() -> None:
    before = document(functions={"f": function("string")})
    after = document(functions={"f": {**function("string"), "description": "does another thing"}})

    assert rows(before, after) == []


def test_a_deprecated_function_is_reported_against_the_function() -> None:
    before = document(functions={"f": function("string")})
    after = document(functions={"f": function("string", deprecation_message="use g")})

    assert rows(before, after) == [("functions", "f", "", "deprecation_message_changed", "->use g")]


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


def test_a_deprecated_attribute_still_reports_against_the_attribute() -> None:
    """One fact at three targets; the attribute case is the one that already worked."""
    before = document(resource_schemas={"a": resource(name={"type": "string"})})
    after = document(resource_schemas={"a": resource(name={"type": "string", "deprecated": True})})

    reported = compare(before, after, CONTEXT)
    assert [(one.path, one.change, one.target) for one in reported] == [
        ("name", "deprecated_set", Target.ATTRIBUTE)
    ]
