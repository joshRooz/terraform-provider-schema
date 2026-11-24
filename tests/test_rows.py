"""The row format: canonical order, a closed vocabulary, and values safe for a shell."""

from __future__ import annotations

from dataclasses import replace

import pytest

from tfschema.rows import (
    CHANGES,
    COLUMNS,
    KINDS,
    MAX_VALUE,
    TARGET_FREE,
    Context,
    Direction,
    Location,
    Row,
    RowError,
    Target,
    order,
    render,
    row,
)
from tfschema.semver import Version
from tfschema.shapes import ATTRIBUTE_FLAGS, IDENTITY_FLAGS
from tfschema.split import KNOWN_SECTIONS


def context(to_version: str = "3.9.1", from_version: str = "3.8.0") -> Context:
    return Context(
        lens="1.17",
        provider="hashicorp/random",
        to_version=Version.parse(to_version),
        from_version=Version.parse(from_version),
    )


def sample(to_version: str = "3.9.1", *, change: str = "required_set", path: str = "length") -> Row:
    return row(Location(context(to_version), "resource_schemas", "random_string"), path, change)


def test_a_row_has_one_field_per_column() -> None:
    assert len(sample().to_tsv().split("\t")) == len(COLUMNS)


def test_the_change_decides_the_target_so_the_two_cannot_disagree() -> None:
    location = Location(context(), "resource_schemas", "a")

    assert row(location, "", "object_removed").target == "object"
    assert row(location, "x", "block_added").target == "block"
    assert row(location, "x", "nesting_changed").target == "block"
    assert row(location, "x", "max_items_changed").target == "block"
    assert row(location, "x", "required_set").target == "attribute"


def test_the_section_decides_the_kind_a_reader_sees() -> None:
    """A reader thinks in resources and data sources, not in document sections."""
    assert row(Location(context(), "resource_schemas", "a"), "x", "required_set").kind == "resource"
    assert (
        row(Location(context(), "data_source_schemas", "a"), "x", "required_set").kind
        == "data_source"
    )
    assert row(Location(context(), "functions", "a"), "x", "required_set").kind == "function"
    assert row(Location(context(), "provider", "provider"), "x", "required_set").kind == "provider"


def test_an_unknown_section_keeps_its_own_name_rather_than_being_guessed_at() -> None:
    """A brand-new schema category is reported as Terraform spelled it."""
    unknown = Location(context(), "wonder_schemas", "a")
    assert row(unknown, "x", "required_set").kind == "wonder_schemas"


def test_every_section_this_tooling_knows_has_a_kind() -> None:
    """The two lists live in different modules, so nothing but a test ties them."""
    assert set(KNOWN_SECTIONS) <= set(KINDS)


def test_a_change_name_and_what_it_records_cannot_disagree() -> None:
    """The affixes are no longer load bearing, but a reader and an awk query read them.

    ``$9=="object_removed"`` is a documented query, so a record whose name says one
    thing and whose fields say another would be a worse state than the affix matching
    this replaced: the renderers would agree with each other and disagree with the
    name a user typed.
    """
    for name, change in CHANGES.items():
        assert name == change.name
        if name.endswith("_added"):
            assert change.direction is Direction.ADDED, name
        elif name.endswith("_removed"):
            assert change.direction is Direction.REMOVED, name
        else:
            assert change.direction is Direction.CHANGED, name
        if name.startswith("object_"):
            assert change.target is Target.OBJECT, name
        elif name.startswith("block_"):
            assert change.target is Target.BLOCK, name


def test_the_vocabulary_covers_every_flag_both_ways() -> None:
    """Six flags, set and cleared, is what a policy question is written against."""
    assert all(f"{flag}_set" in CHANGES for flag in ATTRIBUTE_FLAGS)
    assert all(f"{flag}_cleared" in CHANGES for flag in ATTRIBUTE_FLAGS)
    assert len(CHANGES) == 12 + 2 * len(ATTRIBUTE_FLAGS) + 2 * len(IDENTITY_FLAGS)


def test_a_change_outside_the_vocabulary_is_refused() -> None:
    """Closed is the point: it is what makes the file greppable."""
    with pytest.raises(RowError, match="not in the change vocabulary"):
        row(Location(context(), "resource_schemas", "a"), "x", "became_interesting")


def test_values_are_made_safe_for_a_tab_separated_line() -> None:
    """A deprecation message is prose from provider code and can contain anything."""
    written = row(
        Location(context(), "resource_schemas", "a"),
        "x",
        "deprecation_message_changed",
        after="use\ty\ninstead  please",
        target=Target.ATTRIBUTE,
    ).to_tsv()

    assert len(written.split("\t")) == len(COLUMNS)
    assert "\n" not in written
    assert written.split("\t")[10] == "use y instead please"


def test_a_long_value_is_truncated_rather_than_bloating_the_file() -> None:
    written = row(
        Location(context(), "resource_schemas", "a"),
        "x",
        "deprecation_message_changed",
        after="y" * (MAX_VALUE * 2),
        target=Target.ATTRIBUTE,
    ).to_tsv()

    value = written.split("\t")[10]
    assert len(value) == MAX_VALUE
    assert value.endswith("…")


def test_rows_are_ordered_lens_first() -> None:
    """A matrix is read lens by lens, so a reader wants each lens's answer together."""
    rows = order([replace(sample(), lens="1.7"), replace(sample(), lens="1.17")])
    assert [entry.lens for entry in rows] == ["1.17", "1.7"]


def test_ordering_is_stable_within_a_lens() -> None:
    rows = order(
        [
            sample(change="required_set", path="length"),
            sample(change="optional_cleared", path="length"),
            sample(change="type_changed", path="keepers"),
        ]
    )
    assert [(entry.path, entry.change) for entry in rows] == [
        ("keepers", "type_changed"),
        ("length", "optional_cleared"),
        ("length", "required_set"),
    ]


def test_the_header_names_the_columns_and_is_inert() -> None:
    """A leading # keeps it out of every awk and sort filter the documentation uses."""
    first = render([sample()]).splitlines()[0]
    assert first.startswith("# ")
    assert first.removeprefix("# ").split("\t") == list(COLUMNS)


def test_duplicate_observations_collapse() -> None:
    """Two lenses can see the same change, and a decomposed object can reach a path twice."""
    assert len(order([sample(), sample()])) == 1


def test_the_order_is_total_so_output_never_varies() -> None:
    """Without the versions in the key these would sort equal, and set order would show."""
    rows = order([sample("3.9.1"), sample("3.8.1")])
    assert [str(entry.to_version) for entry in rows] == ["3.8.1", "3.9.1"]


def test_versions_order_semantically_not_lexically() -> None:
    rows = order([sample("3.10.0"), sample("3.9.0")])
    assert [str(entry.to_version) for entry in rows] == ["3.9.0", "3.10.0"]


def test_the_changes_with_more_than_one_target_declare_none() -> None:
    """Deprecation attaches to an object, a block and an attribute, so it names none."""
    for name in TARGET_FREE:
        assert CHANGES[name].target is None, name
    assert all(
        change.target is not None for name, change in CHANGES.items() if name not in TARGET_FREE
    )


def test_a_change_with_no_target_of_its_own_refuses_to_guess() -> None:
    """Defaulting it would file a deprecated resource as a deprecated attribute."""
    with pytest.raises(RowError, match="has to say which one it saw"):
        row(Location(context(), "resource_schemas", "a"), "", "deprecated_set")


def test_a_target_that_contradicts_the_vocabulary_is_refused() -> None:
    """The vocabulary knows where required_set can occur; a caller cannot overrule it."""
    with pytest.raises(RowError, match="cannot record object"):
        row(
            Location(context(), "resource_schemas", "a"),
            "x",
            "required_set",
            target=Target.OBJECT,
        )


def test_a_target_that_agrees_with_the_vocabulary_is_accepted() -> None:
    """So a walker can name the target of every row it builds, not only the open ones."""
    location = Location(context(), "resource_schemas", "a")
    assert row(location, "x", "required_set", target=Target.ATTRIBUTE).target is Target.ATTRIBUTE
