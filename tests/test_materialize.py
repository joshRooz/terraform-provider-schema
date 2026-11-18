"""Materializing a side: the validation ladder, and one init serving every lens.

The generator is faked, which is the point of its being a protocol: these tests drive
the real pipeline — workspace, init, dump, validate — against two schema documents
held as fixtures rather than against a 168 megabyte provider download.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tfschema.materialize import MaterializeError, Materializer
from tfschema.scope import Cell, Lens
from tfschema.semver import Version
from tfschema.terraform import Report

from .conftest import RANDOM_ADDRESS, cell, load_fixture


class FakeTerraform:
    """A generator that writes a fixture, and reports whatever it is told to report."""

    def __init__(
        self,
        lens: Lens,
        *,
        document: object | None = None,
        platform: str | None = None,
        resolved: str | None = "3.9.1",
        reported_version: str | None = None,
    ) -> None:
        self.lens = lens
        self.document = document if document is not None else load_fixture("random-3.9.1.json")
        self.platform = platform or cell("random/1.17").platform
        self.resolved = resolved
        self.reported_version = reported_version or str(lens.version)
        self.inits = 0
        self.dumps = 0

    def report(self, directory: Path | None = None) -> Report:
        selections = (
            {RANDOM_ADDRESS: Version.parse(self.resolved)} if self.resolved is not None else {}
        )
        return Report(
            terraform_version=Version.parse(self.reported_version),
            platform=self.platform,
            provider_selections=selections,
        )

    def init(self, directory: Path) -> None:
        self.inits += 1

    def providers_schema(self, directory: Path, destination: Path) -> None:
        self.dumps += 1
        text = self.document if isinstance(self.document, str) else json.dumps(self.document)
        destination.write_text(text, encoding="utf-8", newline="\n")


def materializer(
    root: Path, generators: dict[Lens, FakeTerraform] | None = None
) -> tuple[Materializer, dict[Lens, FakeTerraform]]:
    built: dict[Lens, FakeTerraform] = generators if generators is not None else {}

    def resolve(lens: Lens) -> FakeTerraform:
        return built.setdefault(lens, FakeTerraform(lens))

    return Materializer(work_root=root, resolve=resolve), built


def test_one_version_is_read_through_one_lens(executable_root: Path) -> None:
    generate, _ = materializer(executable_root)
    target: Cell = cell("random/1.17")

    sides = generate.materialize(target, Version.parse("3.9.1"), lenses=(target.lens,))

    assert len(sides) == 1
    assert sides[0].cell.label == "random/1.17"
    assert str(sides[0].version) == "3.9.1"
    assert sides[0].terraform_version == target.lens.version


def test_a_matrix_of_lenses_costs_one_init(executable_root: Path) -> None:
    """A provider binary depends on the provider version alone, so init is paid once.

    This is the whole economics of the tool: asking about four Terraform versions
    costs what asking about one costs, plus a schema dump each.
    """
    generate, built = materializer(executable_root)
    lenses = (Lens.parse("1.17.2"), Lens.parse("1.7.5"), Lens.parse("1.12.2"))

    sides = generate.materialize(cell("random/1.17"), Version.parse("3.9.1"), lenses=lenses)

    assert [side.cell.lens.label for side in sides] == ["1.17", "1.7", "1.12"]
    assert sum(generator.inits for generator in built.values()) == 1
    assert sum(generator.dumps for generator in built.values()) == 3


def test_the_newest_lens_initializes(executable_root: Path) -> None:
    """An older Terraform can read a directory a newer one initialized, not the reverse."""
    generate, built = materializer(executable_root)
    older, newer = Lens.parse("1.7.5"), Lens.parse("1.17.2")

    generate.materialize(cell("random/1.7"), Version.parse("3.9.1"), lenses=(older, newer))

    assert built[newer].inits == 1
    assert built[older].inits == 0


def test_an_undeclared_lens_is_resolved_like_any_other(executable_root: Path) -> None:
    generate, _ = materializer(executable_root)
    sides = generate.materialize(
        cell("random/1.17"), Version.parse("3.9.1"), lenses=(Lens.parse("1.9.8"),)
    )
    assert sides[0].cell.label == "random/1.9"


def test_a_lens_that_reports_another_version_is_refused(executable_root: Path) -> None:
    """A lens is a content axis, so reading through the wrong one answers another question."""
    lens = Lens.parse("1.17.2")
    generate, _ = materializer(
        executable_root, {lens: FakeTerraform(lens, reported_version="1.16.4")}
    )

    with pytest.raises(MaterializeError, match=re.escape("reports Terraform 1.16.4")):
        generate.materialize(cell("random/1.17"), Version.parse("3.9.1"), lenses=(lens,))


def test_an_empty_document_is_refused(executable_root: Path) -> None:
    """The first rung of the validation ladder: an empty dump is never compared."""
    lens = Lens.parse("1.17.2")
    generate, _ = materializer(executable_root, {lens: FakeTerraform(lens, document="")})

    with pytest.raises(MaterializeError, match="empty schema document"):
        generate.materialize(cell("random/1.17"), Version.parse("3.9.1"), lenses=(lens,))


def test_unparseable_output_is_refused(executable_root: Path) -> None:
    lens = Lens.parse("1.17.2")
    generate, _ = materializer(executable_root, {lens: FakeTerraform(lens, document="{not json")})

    with pytest.raises(MaterializeError, match="not valid JSON"):
        generate.materialize(cell("random/1.17"), Version.parse("3.9.1"), lenses=(lens,))


def test_a_document_about_another_provider_is_refused(executable_root: Path) -> None:
    """Measured: this command exits zero in an uninitialized directory and emits this."""
    lens = Lens.parse("1.17.2")
    generate, _ = materializer(
        executable_root, {lens: FakeTerraform(lens, document={"format_version": "1.0"})}
    )

    expected = re.escape("does not describe registry.terraform.io")
    with pytest.raises(MaterializeError, match=expected):
        generate.materialize(cell("random/1.17"), Version.parse("3.9.1"), lenses=(lens,))


def test_a_mismatched_platform_is_refused(executable_root: Path) -> None:
    """Eligibility is filtered against a platform, so reading on another one is a lie."""
    lens = Lens.parse("1.17.2")
    generate, _ = materializer(
        executable_root, {lens: FakeTerraform(lens, platform="darwin_arm64")}
    )

    with pytest.raises(MaterializeError, match=re.escape("darwin_arm64")):
        generate.materialize(cell("random/1.17"), Version.parse("3.9.1"), lenses=(lens,))


def test_a_constraint_resolving_elsewhere_is_refused(executable_root: Path) -> None:
    lens = Lens.parse("1.17.2")
    generate, _ = materializer(executable_root, {lens: FakeTerraform(lens, resolved="3.8.0")})

    expected = re.escape("asked for 3.9.1 but terraform resolved 3.8.0")
    with pytest.raises(MaterializeError, match=expected):
        generate.materialize(cell("random/1.17"), Version.parse("3.9.1"), lenses=(lens,))


def test_no_resolution_at_all_is_refused(executable_root: Path) -> None:
    lens = Lens.parse("1.17.2")
    generate, _ = materializer(executable_root, {lens: FakeTerraform(lens, resolved=None)})

    with pytest.raises(MaterializeError, match="resolved no version"):
        generate.materialize(cell("random/1.17"), Version.parse("3.9.1"), lenses=(lens,))


def test_cells_spanning_providers_are_not_a_thing(executable_root: Path) -> None:
    """One materialization is one provider version; the lens is the only thing that varies."""
    generate, _ = materializer(executable_root)
    sides = generate.materialize(
        cell("random/1.17"),
        Version.parse("3.9.1"),
        lenses=(Lens.parse("1.17.2"), Lens.parse("1.7.5")),
    )
    assert {side.cell.provider.source for side in sides} == {"hashicorp/random"}


def test_the_provenance_describes_where_a_tree_came_from(executable_root: Path) -> None:
    generate, _ = materializer(executable_root)
    target = cell("random/1.17")
    side = generate.materialize(target, Version.parse("3.9.1"), lenses=(target.lens,))[0]

    provenance = side.provenance
    assert provenance.address == RANDOM_ADDRESS
    assert str(provenance.provider_version) == "3.9.1"
    assert str(provenance.terraform_version) == "1.17.2"


def test_the_working_directory_does_not_survive(executable_root: Path) -> None:
    """Nothing is stored: the only trace of a comparison is what it printed."""
    generate, _ = materializer(executable_root)
    target = cell("random/1.17")
    generate.materialize(target, Version.parse("3.9.1"), lenses=(target.lens,))

    leftovers = [path for path in executable_root.iterdir() if path.name.startswith("workspace-")]
    assert leftovers == []
