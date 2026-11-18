"""The ``export`` command, driven through ``main`` with no network.

``export`` reaches Terraform, which has no seam at the command layer yet:
``materializer`` builds a real materializer around tenv. The factory is therefore
monkeypatched in the module that imported it, which is the narrowest seam there is
today — a later refactor is expected to introduce a real one. Everything below the
patch is the production code: the split and its refusals all run for real, against
fixtures and against documents in Terraform's own shape.

``versions`` is served by the same command module; its tests are in
``test_versions_command.py``.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest

from tfschema import split as split_module
from tfschema.cli import main
from tfschema.commands import export
from tfschema.materialize import Material
from tfschema.scope import Cell, Lens
from tfschema.semver import Version

from .conftest import RANDOM_ADDRESS, REPOSITORY_ROOT, cell, side

MANIFEST = str(REPOSITORY_ROOT / "providers.json")

#: Where one exported subtree lands under ``--out``, for the declared random cell.
RANDOM_SUBTREE = "1.17/registry.terraform.io/hashicorp/random"


class FakeMaterializer:
    """Stands in for a generation: the sides Terraform would have produced.

    Keeps ``Materializer.materialize``'s signature, so a command cannot pass it
    something the real one would refuse, and records what it was asked for.
    """

    def __init__(self, sides: tuple[Material, ...]) -> None:
        self.sides = sides
        self.roots: list[Path] = []
        self.calls: list[tuple[str, str, tuple[str, ...]]] = []

    def materialize(
        self, cell: Cell, version: Version, *, lenses: Iterable[Lens] | None = None
    ) -> tuple[Material, ...]:
        wanted = tuple(lenses) if lenses is not None else (cell.lens,)
        self.calls.append((cell.label, str(version), tuple(lens.label for lens in wanted)))
        return self.sides


def material(document: object, scope: str = "random/1.17") -> Material:
    """One side holding a document written here rather than generated."""
    target: Cell = cell(scope)
    return Material(
        cell=target,
        version=Version.parse("3.9.1"),
        document=document,
        terraform_version=target.lens.version,
    )


def inject_sides(monkeypatch: pytest.MonkeyPatch, sides: tuple[Material, ...]) -> FakeMaterializer:
    """Replace the materializer factory ``export`` imported, so nothing is downloaded."""
    fake = FakeMaterializer(sides)

    def factory(root: Path) -> FakeMaterializer:
        fake.roots.append(root)
        return fake

    monkeypatch.setattr(export, "materializer", factory)
    return fake


def forbid_generation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail loudly if a run reaches Terraform, which an error path must not do."""

    def factory(root: Path) -> FakeMaterializer:
        raise AssertionError(f"nothing should be generated in {root}")

    monkeypatch.setattr(export, "materializer", factory)


def test_export_writes_one_subtree_per_declared_lens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Schema output is a function of the Terraform version, so each lens is its own tree."""
    fake = inject_sides(monkeypatch, (side("random/1.17", "3.9.1"), side("random/1.7", "3.9.1")))
    out = tmp_path / "schema"

    status = main(
        [
            "export",
            "random",
            "3.9.1",
            "--out",
            str(out),
            "--manifest",
            MANIFEST,
            "--work-root",
            str(tmp_path / "work"),
        ]
    )

    assert status == 0
    assert capsys.readouterr().out == (
        f"{out}/1.17/registry.terraform.io/hashicorp/random: 13 objects in 3 sections\n"
        "  sections ephemeral_resource_schemas, provider, resource_schemas\n"
        f"{out}/1.7/registry.terraform.io/hashicorp/random: 13 objects in 3 sections\n"
        "  sections ephemeral_resource_schemas, provider, resource_schemas\n"
    )
    assert fake.calls == [("random/1.17", "3.9.1", ("1.17", "1.7"))]
    assert fake.roots == [tmp_path / "work"]
    assert (out / RANDOM_SUBTREE / "_meta.json").is_file()
    assert (out / "1.7/registry.terraform.io/hashicorp/random/provider.json").is_file()


def test_export_records_the_provenance_of_each_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The lens a tree was read through is the one the side reported, not the label."""
    inject_sides(monkeypatch, (side("random/1.17", "3.9.1"),))
    out = tmp_path / "schema"

    assert main(["export", "random", "3.9.1", "--out", str(out), "--manifest", MANIFEST]) == 0
    capsys.readouterr()

    written = (out / RANDOM_SUBTREE / "_meta.json").read_text(encoding="utf-8")
    assert f'"provider": "{RANDOM_ADDRESS}"' in written
    assert '"provider_version": "3.9.1"' in written
    assert '"terraform_version": "1.17.2"' in written


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        (["--lens", "1.7"], ("1.7",)),
        (["--lens", "1.17", "--lens", "1.7"], ("1.17", "1.7")),
        (["--lens", "1.17,1.7"], ("1.17", "1.7")),
        (["--lens", "1.7", "--lens", "1.7"], ("1.7",)),
        (["--lens", "1.9.8"], ("1.9",)),
    ],
    ids=[
        "one declared label",
        "the flag repeated",
        "comma separated",
        "a repeat is collapsed",
        "an undeclared version is its own lens",
    ],
)
def test_export_reads_through_the_lenses_it_was_given(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    flags: list[str],
    expected: tuple[str, ...],
) -> None:
    fake = inject_sides(monkeypatch, (side("random/1.17", "3.9.1"),))

    out = str(tmp_path / "schema")
    status = main(["export", "random", "3.9.1", "--out", out, "--manifest", MANIFEST, *flags])
    capsys.readouterr()

    assert status == 0
    # The cell is named for the first lens asked for, declared or not, and the rest
    # of the matrix travels alongside it.
    assert fake.calls == [(f"random/{expected[0]}", "3.9.1", expected)]


def test_export_names_the_sections_that_are_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Git cannot track an empty directory, so the report is where it shows up."""
    document = {
        "format_version": "1.0",
        "provider_schemas": {
            RANDOM_ADDRESS: {
                "provider": {"version": 0},
                "resource_schemas": {"random_pet": {"version": 0}},
                "functions": {},
            }
        },
    }
    inject_sides(monkeypatch, (material(document),))
    out = tmp_path / "schema"

    status = main(["export", "random", "3.9.1", "--out", str(out), "--manifest", MANIFEST])

    assert status == 0
    assert capsys.readouterr().out == (
        f"{out}/{RANDOM_SUBTREE}: 2 objects in 3 sections\n"
        "  sections functions, provider, resource_schemas\n"
        "  empty    functions\n"
    )
    assert not (out / RANDOM_SUBTREE / "functions").exists()


def test_export_passes_a_split_warning_through(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The thresholds exist because one real AWS resource is legitimately 27.5 MB."""
    monkeypatch.setattr(split_module, "WARN_FILE_BYTES", 2048)
    inject_sides(monkeypatch, (side("random/1.17", "3.9.1"),))

    status = main(
        ["export", "random", "3.9.1", "--out", str(tmp_path / "schema"), "--manifest", MANIFEST]
    )
    lines = capsys.readouterr().out.splitlines()

    assert status == 0
    warnings = [line for line in lines if line.startswith("  warning: ")]
    assert warnings, lines
    assert all("unusually large" in warning for warning in warnings)


def test_a_split_warning_is_painted_as_a_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The one role every ``warning:`` line in this tool goes through."""
    monkeypatch.setattr(split_module, "WARN_FILE_BYTES", 2048)
    inject_sides(monkeypatch, (side("random/1.17", "3.9.1"),))

    arguments = ["export", "random", "3.9.1", "--out", str(tmp_path / "s"), "--color", "always"]
    assert main([*arguments, "--manifest", MANIFEST]) == 0

    lines = capsys.readouterr().out.splitlines()
    warnings = [line for line in lines if "unusually large" in line]
    assert warnings, lines
    assert all(line.startswith("  \033[33mwarning: ") for line in warnings), warnings
    # The destination heading is a heading, and the labels beside the section lists
    # are labels, so the yellow means one thing only.
    assert lines[0].startswith("\033[1m"), lines[0]
    assert "\033[1;34msections\033[0m" in lines[1], lines[1]


def test_export_refuses_a_section_nothing_here_understands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A brand-new schema category must be an event, not a directory nobody noticed."""
    document: dict[str, Any] = {
        "format_version": "1.0",
        "provider_schemas": {
            RANDOM_ADDRESS: {
                "provider": {"version": 0},
                "telepathy_schemas": {"random_hunch": {"version": 0}},
            }
        },
    }
    inject_sides(monkeypatch, (material(document),))

    refused = main(
        ["export", "random", "3.9.1", "--out", str(tmp_path / "refused"), "--manifest", MANIFEST]
    )
    assert refused == 1
    assert "unrecognized section" in capsys.readouterr().err

    allowed = main(
        [
            "export",
            "random",
            "3.9.1",
            "--out",
            str(tmp_path / "allowed"),
            "--manifest",
            MANIFEST,
            "--allow-new-sections",
        ]
    )
    assert allowed == 0
    assert "telepathy_schemas" in capsys.readouterr().out
    assert (tmp_path / "allowed" / RANDOM_SUBTREE / "telepathy_schemas/random_hunch.json").is_file()


def test_export_refuses_a_document_about_another_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The split checks the provenance it was handed against the document itself."""
    document = {
        "format_version": "1.0",
        "provider_schemas": {"registry.terraform.io/hashicorp/tls": {"provider": {"version": 0}}},
    }
    inject_sides(monkeypatch, (material(document),))

    status = main(
        ["export", "random", "3.9.1", "--out", str(tmp_path / "schema"), "--manifest", MANIFEST]
    )

    assert status == 1
    assert "it describes: registry.terraform.io/hashicorp/tls" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        (["google", "1.0.0"], "no provider named 'google' in the manifest"),
        (["random", "not-a-version"], "version: "),
        (["random", "3.9.1", "--lens", "nonsense"], "not a Terraform version"),
    ],
    ids=["an undeclared short name", "a version that is not one", "a lens that is not one"],
)
def test_export_reports_what_it_cannot_resolve_before_generating(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    arguments: list[str],
    expected: str,
) -> None:
    forbid_generation(monkeypatch)

    status = main(["export", *arguments, "--out", str(tmp_path / "schema"), "--manifest", MANIFEST])

    assert status == 1
    assert expected in capsys.readouterr().err
    assert not (tmp_path / "schema").exists()


def test_export_with_nothing_declared_asks_for_a_lens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A full address says which provider, but nothing says which Terraform to read with."""
    monkeypatch.chdir(tmp_path)
    forbid_generation(monkeypatch)

    status = main(["export", "hashicorp/random", "3.9.1", "--out", str(tmp_path / "schema")])

    assert status == 1
    assert "name one with --lens, for example --lens 1.17.2" in capsys.readouterr().err


def test_exporting_twice_into_one_destination_warns_and_still_succeeds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """``--out`` is documented as absent or empty, and the second run is where it is not.

    The warning names the lens subtree rather than ``--out`` itself, because that is
    the directory written whole and the one ``merge`` is pointed at. The exit status
    is unchanged: a populated destination still succeeds.
    """
    inject_sides(monkeypatch, (side("random/1.17", "3.9.1"),))
    out = tmp_path / "schema"
    arguments = ["export", "random", "3.9.1", "--out", str(out), "--manifest", MANIFEST]

    assert main(arguments) == 0
    assert "warning: " not in capsys.readouterr().out

    assert main(arguments) == 0

    lines = capsys.readouterr().out.splitlines()
    assert lines == [
        f"{out}/{RANDOM_SUBTREE}: 13 objects in 3 sections",
        "  sections ephemeral_resource_schemas, provider, resource_schemas",
        f"  warning: {out}/{RANDOM_SUBTREE} was not empty "
        "(_meta.json, ephemeral_resource_schemas, provider.json, and 1 more); the tree "
        "is written whole, so an object an earlier export left behind is still here and "
        "merge will read it back as part of this one",
    ]
