"""Comparing provider-defined functions: the call shape a caller depends on."""

from __future__ import annotations

from typing import Any

from tfschema.changes import compare
from tfschema.rows import Target

from .conftest import COMPARISON, RANDOM_ADDRESS, document, rows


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

    reported = compare(before, after, COMPARISON)
    assert [(one.change, one.before, one.after, one.target) for one in reported] == [
        ("signature_changed", "(string) -> string", "(string) -> object", Target.OBJECT)
    ]


def test_a_variadic_tail_is_marked_the_way_terraform_marks_it() -> None:
    before = document(functions={"f": function("string")})
    after = document(
        functions={"f": function("string", variadic_parameter={"name": "rest", "type": "number"})}
    )

    reported = compare(before, after, COMPARISON)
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
