"""The machine-readable document: the contract a program is built against.

A format a program parses is a promise, so the tests here are about the promise and
not about the rendering: that the keys are the ones documented, that the shape does
not change with the question asked, that a value a change does not carry is ``null``
rather than the empty string, and that every vocabulary in the document is the one
:mod:`tfschema.rows` closed.
"""

from __future__ import annotations

import json
from typing import Any

from tfschema.diff import compare
from tfschema.payload import SCHEMA_VERSION, payload, render
from tfschema.rows import CHANGES, KINDS

from .conftest import side

#: Every key a change object carries, in order. Changing this list is changing the
#: contract, which is what ``schema_version`` exists to announce.
CHANGE_KEYS = ("kind", "name", "path", "target", "change", "before", "after")

COMPARISON_KEYS = ("provider", "from", "to", "counts", "changes")

#: Each side of a comparison carries both versions, whichever axis moved.
SIDE_KEYS = ("provider_version", "terraform_version")


def release() -> dict[str, Any]:
    """The provider axis: one lens held fixed, the provider version moving."""
    return payload([compare(side("random/1.17", "3.8.0"), side("random/1.17", "3.9.1"))])


def lens_axis() -> dict[str, Any]:
    """The other axis: one provider version, read through two Terraform versions."""
    return payload([compare(side("random/1.7", "3.9.1"), side("random/1.17", "3.9.1"))])


def comparisons(document: dict[str, Any]) -> list[dict[str, Any]]:
    found = document["comparisons"]
    assert isinstance(found, list)
    return found


def test_the_document_announces_its_own_version() -> None:
    """A consumer that reads this knows whether it can trust the rest."""
    document = release()
    assert document["schema_version"] == SCHEMA_VERSION
    assert isinstance(document["tool_version"], str)
    assert document["tool_version"]


def test_a_comparison_carries_exactly_the_documented_keys() -> None:
    assert tuple(comparisons(release())[0]) == COMPARISON_KEYS


def test_a_change_carries_exactly_the_documented_keys() -> None:
    for change in comparisons(release())[0]["changes"]:
        assert tuple(change) == CHANGE_KEYS


def test_each_side_carries_exactly_the_documented_keys() -> None:
    for comparison in comparisons(release()) + comparisons(lens_axis()):
        for side_name in ("from", "to"):
            assert tuple(comparison[side_name]) == SIDE_KEYS


def test_both_axes_produce_the_same_shape() -> None:
    """Nothing to branch on, whichever axis moved: both sides always carry both."""
    assert tuple(comparisons(release())[0]) == tuple(comparisons(lens_axis())[0])


def test_the_provider_axis_holds_terraform_still() -> None:
    comparison = comparisons(release())[0]
    assert comparison["from"]["terraform_version"] == comparison["to"]["terraform_version"]
    assert comparison["from"]["provider_version"] != comparison["to"]["provider_version"]


def test_the_lens_axis_holds_the_provider_still() -> None:
    comparison = comparisons(lens_axis())[0]
    assert comparison["from"]["provider_version"] == comparison["to"]["provider_version"]
    assert comparison["from"]["terraform_version"] == "1.7.5"
    assert comparison["to"]["terraform_version"] == "1.17.2"


def test_the_provider_is_named_by_its_address_not_its_short_name() -> None:
    """Which is the identity Terraform itself uses, and unambiguous between registries."""
    assert comparisons(release())[0]["provider"] == "registry.terraform.io/hashicorp/random"


def test_the_counts_agree_with_the_changes_listed() -> None:
    comparison = comparisons(release())[0]
    assert comparison["counts"]["changes"] == len(comparison["changes"])
    assert comparison["counts"]["objects"] == 3


def test_a_change_that_carries_no_value_says_null_not_empty() -> None:
    """ "No value" and "the empty string" are different facts, and JSON can tell them apart."""
    added = _one(release(), "object_added")
    assert added["before"] is None
    assert added["after"] is None


def test_a_change_that_carries_a_value_carries_it() -> None:
    deprecated = _one(release(), "deprecation_message_changed")
    assert deprecated["before"] is None
    assert "numeric" in str(deprecated["after"])


def test_every_vocabulary_in_the_document_is_a_closed_one() -> None:
    for comparison in comparisons(lens_axis()):
        for change in comparison["changes"]:
            assert change["change"] in CHANGES
            assert change["kind"] in set(KINDS.values())
            assert change["target"] in {"attribute", "block", "object"}


def test_rendering_is_json_and_ends_with_a_newline() -> None:
    """So a shell can append the document to a file without repairing it."""
    text = render([compare(side("random/1.17", "3.8.0"), side("random/1.17", "3.9.1"))])

    assert text.endswith("}\n")
    assert json.loads(text) == release()


def test_an_empty_comparison_is_a_document_with_no_changes() -> None:
    """Not an error and not an empty file: a program asked a question and got an answer."""
    same = payload([compare(side("random/1.17", "3.9.1"), side("random/1.17", "3.9.1"))])
    comparison = comparisons(same)[0]

    assert comparison["changes"] == []
    assert comparison["counts"] == {"changes": 0, "objects": 0}


def _one(document: dict[str, Any], change: str) -> dict[str, Any]:
    found = next(
        candidate
        for candidate in comparisons(document)[0]["changes"]
        if candidate["change"] == change
    )
    assert isinstance(found, dict)
    return found
