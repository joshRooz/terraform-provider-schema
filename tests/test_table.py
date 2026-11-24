"""The aligned-column format: what a person reads instead of a tab-separated line.

The same rows go through this renderer and the tab-separated one, so the property
worth pinning is that the table loses nothing: the columns line up, a name is printed
whole however long it is, and stripping the color out leaves exactly the plain
rendering.
"""

from __future__ import annotations

import re

from tfschema.color import Palette
from tfschema.rows import Context, Location, Row, Target, row
from tfschema.semver import Version
from tfschema.table import HEADINGS, render

PLAIN = Palette(enabled=False)
COLORED = Palette(enabled=True)

_ESCAPES = re.compile(r"\033\[[0-9;]*m")

CONTEXT = Context(
    lens="1.17",
    provider="hashicorp/azurerm",
    from_version=Version.parse("3.117.1"),
    to_version=Version.parse("4.0.0"),
)


def at(section: str, object_name: str) -> Location:
    """Where a row sits, so the rows below read as one line each."""
    return Location(CONTEXT, section, object_name)


def sample() -> list[Row]:
    return [
        row(at("resource_schemas", "azurerm_cosmosdb_account"), "", "object_removed"),
        row(
            at("resource_schemas", "azurerm_virtual_network"),
            "address_space",
            "type_changed",
            before="list(string)",
            after="set(string)",
        ),
        row(at("data_source_schemas", "azurerm_subnet"), "service_endpoints", "attribute_added"),
    ]


def lines(rows: list[Row], colors: Palette = PLAIN) -> list[str]:
    return render(rows, colors).splitlines()


def test_no_rows_renders_as_nothing() -> None:
    """The caller says `no schema changes`; an empty table would say it twice."""
    assert render([], PLAIN) == ""


def test_the_heading_row_names_the_columns() -> None:
    assert lines(sample())[0].split() == list(HEADINGS)


def cells_at(line: str, starts: list[int]) -> tuple[str, ...]:
    """One line cut at the heading offsets, which is how a reader's eye reads it."""
    bounds = [*starts, len(line)]
    return tuple(line[bounds[index] : bounds[index + 1]].strip() for index in range(len(starts)))


def test_every_cell_sits_under_its_heading() -> None:
    """Which is the whole point of the format, and what `cut --fields` was before it."""
    rendered = lines(sample())
    starts = [rendered[0].index(name) for name in HEADINGS]

    assert [cells_at(line, starts) for line in rendered[1:]] == [
        ("data_source", "azurerm_subnet", "service_endpoints", "attribute_added", ""),
        ("resource", "azurerm_cosmosdb_account", "", "object_removed", ""),
        (
            "resource",
            "azurerm_virtual_network",
            "address_space",
            "type_changed",
            "list(string) → set(string)",
        ),
    ]


def test_no_line_carries_trailing_whitespace() -> None:
    """A table is read in a terminal and pasted into other places; blanks travel."""
    for line in lines(sample()):
        assert line == line.rstrip()


def test_the_kind_is_what_a_reader_thinks_in_not_the_document_section() -> None:
    rendered = lines(sample())
    assert any(line.startswith("resource ") for line in rendered)
    assert any(line.startswith("data_source ") for line in rendered)
    assert "resource_schemas" not in render(sample(), PLAIN)


def test_target_is_not_a_column_because_the_change_already_says_it() -> None:
    assert "target" not in HEADINGS


def test_both_values_read_as_one_change() -> None:
    changed = next(line for line in lines(sample()) if "address_space" in line)
    assert "list(string) → set(string)" in changed


def test_a_missing_side_keeps_the_arrow_so_the_direction_is_visible() -> None:
    gained = row(
        at("resource_schemas", "random_string"),
        "number",
        "deprecation_message_changed",
        after="gone",
        target=Target.ATTRIBUTE,
    )
    lost = row(at("provider", "provider"), "features", "max_items_changed", before="1")

    assert "→ gone" in render([gained], PLAIN)
    assert "1 →" in render([lost], PLAIN)


def test_a_long_name_is_printed_whole() -> None:
    """A name is what a reader pastes into the next command, so it is never cut.

    These two azurerm objects agree for 50 characters and differ only in the last
    word, which is what any abbreviation of the middle or the tail would destroy.
    """
    definition = "azurerm_key_vault_managed_hardware_security_module_role_definition"
    assignment = "azurerm_key_vault_managed_hardware_security_module_role_assignment"
    rendered = render(
        [
            row(at("resource_schemas", definition), "managed_hsm_id", "required_set"),
            row(at("resource_schemas", assignment), "managed_hsm_id", "required_set"),
        ],
        PLAIN,
    )

    names = {line.split()[1] for line in rendered.splitlines()[1:]}
    assert names == {definition, assignment}
    assert "…" not in rendered


def test_a_long_path_is_printed_whole() -> None:
    path = "subnet.private_link_service_network_policies_enabled"
    rendered = render(
        [row(at("resource_schemas", "azurerm_virtual_network"), path, "attribute_added")], PLAIN
    )

    assert path in rendered


def test_color_marks_the_change_and_nothing_else() -> None:
    """A reader scans one column for the removals; coloring the rest defeats that."""
    rendered = render(sample(), COLORED).splitlines()

    added = next(line for line in rendered if "attribute_added" in line)
    removed = next(line for line in rendered if "object_removed" in line)
    changed = next(line for line in rendered if "type_changed" in line)
    assert "\033[32mattribute_added\033[0m" in added
    assert "\033[31mobject_removed\033[0m" in removed
    assert "\033[36mtype_changed\033[0m" in changed
    # The names beside it are untouched, so the color means one thing only.
    assert added.index("\033[") > added.index("azurerm_subnet")


def test_the_heading_row_is_a_label_rather_than_dim() -> None:
    """The column names are information, and dim is the code a terminal may swallow."""
    heading = render(sample(), COLORED).splitlines()[0]

    assert heading.startswith("\033[1;34mkind\033[0m")
    assert "\033[2m" not in heading


def test_stripping_the_color_leaves_the_plain_table() -> None:
    """Alignment is computed on the text, so an escape must not shift a column."""
    assert _ESCAPES.sub("", render(sample(), COLORED)) == render(sample(), PLAIN)


def test_the_order_does_not_depend_on_the_order_asked_for() -> None:
    rows = sample()
    assert render(rows, PLAIN) == render(list(reversed(rows)), PLAIN)
