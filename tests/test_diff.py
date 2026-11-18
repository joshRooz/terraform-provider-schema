"""Comparing two materialized sides, with no repository, no network and no Terraform.

A comparison is a pure function of two documents, so these tests run it against two
real schema documents held as fixtures. The two ``random`` versions differ by exactly
one added object plus two changed deprecation messages, and the added object's name
already exists in another section, which is the case most likely to be got wrong.
"""

from __future__ import annotations

from typing import cast

import pytest

from tfschema.color import Palette
from tfschema.commands.report import report_summary, report_table
from tfschema.diff import Comparison, Status, compare, patch
from tfschema.materialize import Material
from tfschema.rows import Direction
from tfschema.scope import Cell, Lens
from tfschema.semver import Version

from .conftest import cell, load_fixture


def side(scope: str, version: str, fixture: str | None = None) -> Material:
    """One side of a comparison, built straight from a fixture."""
    target: Cell = cell(scope)
    return Material(
        cell=target,
        version=Version.parse(version),
        document=load_fixture(fixture or f"random-{version}.json"),
        terraform_version=target.lens.version,
    )


@pytest.fixture
def release() -> Comparison:
    """The provider axis: one lens held fixed, the version moving."""
    return compare(side("random/1.17", "3.8.0"), side("random/1.17", "3.9.1"))


def test_a_status_serializes_as_the_letter_git_uses() -> None:
    """The letter is the serialized form, so it is what a reader and a test see."""
    assert [status.value for status in Status] == ["A", "M", "D"]
    assert [status.symbol for status in Status] == ["+", "~", "-"]
    assert [status.verb for status in Status] == ["added", "changed", "removed"]


def test_exactly_one_status_travels_each_direction() -> None:
    """Four facts that used to live in four modules, and must still line up as one.

    The verb, the symbol and the palette role were three tables agreeing about one
    letter by convention. They are one declaration now, and this is what stops a
    direction arriving with no status to report it.
    """
    for direction in Direction:
        assert Status.traveling(direction).direction is direction
    assert len({status.direction for status in Status}) == len(list(Status))


def test_the_objects_that_changed_are_named(release: Comparison) -> None:
    assert [(change.section, change.name, change.status) for change in release.objects()] == [
        ("ephemeral_resource_schemas", "random_bytes", "A"),
        ("resource_schemas", "random_password", "M"),
        ("resource_schemas", "random_string", "M"),
    ]


def test_an_added_object_is_distinguished_from_a_changed_one(release: Comparison) -> None:
    """Derived from the rows, so the headline and the detail cannot disagree."""
    statuses = {change.name: change.status for change in release.objects()}
    assert statuses["random_bytes"] == "A"
    assert any(row.change == "object_added" for row in release.rows)


def test_a_name_that_exists_in_two_sections_stays_distinct(release: Comparison) -> None:
    """``random_bytes`` is both a resource and an ephemeral resource here."""
    added = next(change for change in release.objects() if change.status == "A")
    assert added.section == "ephemeral_resource_schemas"
    assert str(added.path) == "ephemeral_resource_schemas/random_bytes.json"


def test_grouping_names_the_kinds_rather_than_the_document_sections(
    release: Comparison,
) -> None:
    """What the summary prints, and what every other format calls the same objects.

    The section a change was found in is still on the change, because that is where
    an export puts the file; the group is the kind, because that is the word a
    reader asks the question in.
    """
    grouped = release.by_kind()
    assert list(grouped) == ["ephemeral_resource", "resource"]
    assert len(grouped["resource"]) == 2
    assert [change.section for change in grouped["ephemeral_resource"]] == [
        "ephemeral_resource_schemas"
    ]


def test_comparing_a_version_with_itself_reports_nothing() -> None:
    same = compare(side("random/1.17", "3.9.1"), side("random/1.17", "3.9.1"))
    assert same.is_empty
    assert same.objects() == ()
    assert patch(same.left, same.right) == ""


def test_the_rows_carry_both_versions(release: Comparison) -> None:
    for row in release.rows:
        assert str(row.from_version) == "3.8.0"
        assert str(row.to_version) == "3.9.1"
        assert row.lens == "1.17"
        assert row.provider == "hashicorp/random"


def test_narrowing_to_one_object_keeps_only_its_rows() -> None:
    narrowed = compare(
        side("random/1.17", "3.8.0"), side("random/1.17", "3.9.1"), object_name="random_string"
    )
    assert {row.name for row in narrowed.rows} == {"random_string"}
    assert len(narrowed.objects()) == 1


def test_a_file_name_is_accepted_where_an_object_name_is_wanted() -> None:
    """An export names the file, so pasting that name back in should work."""
    by_name = compare(
        side("random/1.17", "3.8.0"), side("random/1.17", "3.9.1"), object_name="random_string"
    )
    by_file = compare(
        side("random/1.17", "3.8.0"),
        side("random/1.17", "3.9.1"),
        object_name="random_string.json",
    )
    assert by_name.rows == by_file.rows


def narrowed_to_1_7(version: str) -> Material:
    """The same provider version as Terraform 1.7 would report it.

    ``ephemeral_resource_schemas`` arrives at Terraform 1.10, measured by running one
    provider binary under every minor from 1.6 to 1.17, so an older lens simply does
    not emit the section. Removing it reproduces that narrower view from the 1.17
    document rather than requiring a second fixture per lens.
    """
    document = load_fixture(f"random-{version}.json")
    schemas = cast("dict[str, dict[str, object]]", document["provider_schemas"])
    schemas[next(iter(schemas))].pop("ephemeral_resource_schemas")

    target = cell("random/1.7")
    return Material(
        cell=target,
        version=Version.parse(version),
        document=document,
        terraform_version=target.lens.version,
    )


def test_the_lens_axis_shows_what_a_newer_terraform_exposes() -> None:
    """The second axis, and the reason a Terraform version is content and not a label."""
    comparison = compare(narrowed_to_1_7("3.9.1"), side("random/1.17", "3.9.1"))

    sections = {change.section for change in comparison.objects()}
    assert sections == {"ephemeral_resource_schemas"}
    assert all(row.change == "object_added" for row in comparison.rows)


def test_the_lens_axis_records_the_move_rather_than_claiming_one_side() -> None:
    """Across the Terraform axis the lens is what moved, so the column says so."""
    comparison = compare(narrowed_to_1_7("3.9.1"), side("random/1.17", "3.9.1"))
    assert {row.lens for row in comparison.rows} == {"1.7->1.17"}


def test_an_undeclared_lens_compares_like_any_other() -> None:
    """The manifest declares the default matrix, not the limit of it."""
    ad_hoc = cell("random/1.17").with_lens(Lens.parse("1.12.2"))
    left = Material(
        cell=ad_hoc,
        version=Version.parse("3.8.0"),
        document=load_fixture("random-3.8.0.json"),
        terraform_version=ad_hoc.lens.version,
    )
    comparison = compare(left, side("random/1.17", "3.9.1"))
    assert {row.lens for row in comparison.rows} == {"1.12->1.17"}


def test_the_patch_is_rendered_from_the_bytes_an_export_would_write(release: Comparison) -> None:
    rendered = patch(release.left, release.right)

    assert "ephemeral_resource_schemas/random_bytes.json" in rendered
    assert rendered.startswith("---")
    # Deterministic bytes: two-space indentation and sorted keys, as split writes.
    assert '+  "block": {' in rendered or '+    "block": {' in rendered


def test_the_patch_can_be_narrowed_to_one_object(release: Comparison) -> None:
    rendered = patch(release.left, release.right, object_name="random_string")

    assert "random_string.json" in rendered
    assert "random_password.json" not in rendered


def test_the_patch_names_both_sides_with_their_versions(release: Comparison) -> None:
    rendered = patch(release.left, release.right, object_name="random_string")

    assert "random/1.17 3.8.0/resource_schemas/random_string.json" in rendered
    assert "random/1.17 3.9.1/resource_schemas/random_string.json" in rendered


def test_the_summary_colors_each_object_by_what_happened_to_it(
    release: Comparison, capsys: pytest.CaptureFixture[str]
) -> None:
    """The summary goes through the same palette as the patch, decided once per run."""
    report_summary(release, Palette(enabled=True))
    output = capsys.readouterr().out

    added = next(line for line in output.splitlines() if "random_bytes" in line)
    changed = next(line for line in output.splitlines() if "random_string" in line)
    assert "\033[32m" in added, added
    assert "\033[36m" in changed, changed
    # The kind headings carry the tally and stay unmarked, so the color means
    # one thing only: what happened to the object on that line.
    assert "\033[" not in next(
        line for line in output.splitlines() if line.strip().startswith("resource:")
    )


def test_the_summary_is_plain_when_color_is_off(
    release: Comparison, capsys: pytest.CaptureFixture[str]
) -> None:
    report_summary(release, Palette(enabled=False))
    assert "\033[" not in capsys.readouterr().out


def test_an_empty_comparison_says_so_quietly(capsys: pytest.CaptureFixture[str]) -> None:
    same = compare(side("random/1.17", "3.9.1"), side("random/1.17", "3.9.1"))
    report_summary(same, Palette(enabled=False))
    assert "no schema changes" in capsys.readouterr().out


def test_the_table_names_the_comparison_and_counts_it(
    release: Comparison, capsys: pytest.CaptureFixture[str]
) -> None:
    """The heading carries what every row would otherwise repeat."""
    report_table(release, Palette(enabled=False))
    output = capsys.readouterr().out.splitlines()

    assert output[0] == "random/1.17 3.8.0 -> random/1.17 3.9.1"
    assert output[1].split() == ["kind", "name", "path", "change", "detail"]
    assert output[-1].strip() == "3 change(s) in 3 object(s)"


def test_the_table_and_the_summary_agree_on_the_count(
    release: Comparison, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two renderings of one comparison, so a reader can switch without recounting."""
    report_summary(release, Palette(enabled=False))
    summary = capsys.readouterr().out.splitlines()[-1]
    report_table(release, Palette(enabled=False))
    table = capsys.readouterr().out.splitlines()[-1]

    assert summary == table


def test_both_renderers_dim_the_count_they_end_with(
    release: Comparison, capsys: pytest.CaptureFixture[str]
) -> None:
    """The count is worded in one place, and now painted in one place as well.

    The table dimmed it and the summary printed it bare, which is the drift the
    docstring on ``_tail`` had been narrowed to stop claiming.
    """
    report_summary(release, Palette(enabled=True))
    summary = capsys.readouterr().out.splitlines()[-1]
    report_table(release, Palette(enabled=True))
    table = capsys.readouterr().out.splitlines()[-1]

    assert summary == table
    assert summary == "\033[2m  3 change(s) in 3 object(s)\033[0m"


def test_an_empty_comparison_says_so_in_the_table_too(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An empty table would say it twice, so the renderer leaves it to the caller."""
    same = compare(side("random/1.17", "3.9.1"), side("random/1.17", "3.9.1"))
    report_table(same, Palette(enabled=False))
    assert "no schema changes" in capsys.readouterr().out
