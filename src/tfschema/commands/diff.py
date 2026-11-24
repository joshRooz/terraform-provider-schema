"""The ``diff`` command: what changed, across a matrix of Terraform versions.

Both sides are generated on the spot. One ``terraform init`` serves every lens,
because a provider binary depends on the provider version alone, so asking about four
Terraform versions costs no more than asking about one: two inits for the pair, then
one schema dump per lens. For AWS that is about 336 megabytes and 25 seconds, where
reading the whole published history would be some 96 gigabytes.

This module reads the arguments and decides which comparisons to make.
:mod:`tfschema.commands.formats` decides which renderer writes them out, and
:mod:`tfschema.commands.report` is what three of those renderers print through.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

from tfschema.color import palette
from tfschema.commands.arguments import (
    PROVIDER_HELP,
    Subcommands,
    add_color_argument,
    add_lens_argument,
    add_manifest_argument,
    add_work_root_argument,
    subcommand,
)
from tfschema.commands.formats import DEFAULT_FORMAT, FORMATS, Rendering, format_help, format_named
from tfschema.commands.resolve import (
    cell_for,
    manifest_for,
    parse_version,
    requested_lenses,
    work_root,
)
from tfschema.commands.wiring import materializer, registry_for
from tfschema.diff import Comparison, DiffError, compare
from tfschema.eligibility import require
from tfschema.scope import Cell, Manifest
from tfschema.semver import Version
from tfschema.shapes import unknown


@dataclass(frozen=True)
class Options:
    """What ``diff`` was asked for, read off the parsed command line once.

    An :class:`argparse.Namespace` is a bag of ``Any``, so every ``arguments.x``
    below it was unchecked and a flag renamed in one place and read in another would
    have failed at a user's terminal. Reading them into a record here is what puts
    the rest of this module under the type checker.
    """

    provider: str
    from_version: str
    to_version: str | None
    manifest: Path | None
    lens: list[str] | None
    across_lenses: list[str] | None
    object_name: str | None
    output: str
    color: str
    work_root: Path | None
    no_eligibility_check: bool

    @classmethod
    def read(cls, arguments: argparse.Namespace) -> Options:
        return cls(
            provider=arguments.provider,
            from_version=arguments.from_version,
            to_version=arguments.to_version,
            manifest=arguments.manifest,
            lens=arguments.lens,
            across_lenses=arguments.across_lenses,
            object_name=arguments.object_name,
            output=arguments.output,
            color=arguments.color,
            work_root=arguments.work_root,
            no_eligibility_check=arguments.no_eligibility_check,
        )


#: Shown under ``tfschema diff --help``.
_DESCRIPTION = (
    "Generates both sides and compares them. Along the provider axis the lens is "
    "held fixed and the version moves; with --across-lenses the version is held "
    "fixed and the lens moves, which is what shows the surface a newer Terraform "
    "exposes. Nothing is stored: the working directories are removed on the way out."
)

#: Also shown under ``tfschema diff --help``. Examples carry a question each, because
#: the flag list says what the options are and a reader still has to work out which
#: ones answer the question they arrived with.
_EXAMPLES = r"""examples:
  # what a release changed, through every lens the manifest declares
  tfschema diff azurerm 3.117.1 4.0.0

  # one declared lens, and one version declared nowhere, which installs itself
  tfschema diff random 3.8.0 3.9.1 --lens 1.17 --lens 1.12.2

  # expand one object: which fields moved, then the exact text
  tfschema diff azurerm 3.117.1 4.0.0 --object azurerm_cosmosdb_account --format table
  tfschema diff azurerm 3.117.1 4.0.0 --object azurerm_cosmosdb_account --format patch

  # every argument a release made mandatory, and everything it removed outright
  tfschema diff aws 6.68.0 6.69.1 --format tsv | awk -F'\t' '$9=="required_set"'
  tfschema diff aws 6.68.0 6.69.1 --format tsv | awk -F'\t' '$9=="object_removed"'

  # the other axis: what upgrading Terraform would expose, at one provider version
  tfschema diff random 3.9.1 --across-lenses 1.7 1.17

EXAMPLES.md has these with their output, and the query recipes worked through.
"""


def register(subcommands: Subcommands) -> None:
    command = subcommand(
        subcommands,
        "diff",
        summary="compare two provider versions, or one version across two Terraform versions",
        description=_DESCRIPTION,
        epilog=_EXAMPLES,
    )
    command.add_argument("provider", help=PROVIDER_HELP)
    command.add_argument(
        "from_version",
        metavar="FROM_VERSION",
        help="the version to compare from, or the single version to read with --across-lenses",
    )
    command.add_argument(
        "to_version",
        metavar="TO_VERSION",
        nargs="?",
        help="the version to compare to; leave it out with --across-lenses",
    )
    add_manifest_argument(command)
    add_lens_argument(command)
    command.add_argument(
        "--across-lenses",
        nargs=2,
        metavar=("VERSION", "VERSION"),
        help=(
            "the other axis: hold the provider version still and compare two Terraform "
            "versions, which shows what upgrading Terraform would expose"
        ),
    )
    command.add_argument(
        "--object",
        dest="object_name",
        metavar="NAME",
        help=(
            "limit to one object, under every kind that holds that name: an object name "
            "is unique only within its kind, so a resource and a data source sharing one "
            "are both reported"
        ),
    )
    _add_presentation_arguments(command)
    add_work_root_argument(command)
    command.add_argument(
        "--no-eligibility-check",
        action="store_true",
        help=(
            "skip the registry lookup that checks both versions can be read here before "
            "anything downloads. Only useful offline, or against a registry that does "
            "not list a version it will still serve"
        ),
    )
    command.set_defaults(handler=_diff)


def _add_presentation_arguments(command: argparse.ArgumentParser) -> None:
    """How the result is rendered: which of the five formats, and whether in color."""
    command.add_argument(
        "--format",
        dest="output",
        choices=tuple(FORMATS),
        default=DEFAULT_FORMAT,
        help=format_help(),
    )
    add_color_argument(
        command,
        what="the summary, the table and the patch",
        note=". tsv and json are never colored",
    )


def _diff(arguments: argparse.Namespace) -> int:
    options = Options.read(arguments)
    manifest = manifest_for(options.manifest)
    labels = options.across_lenses
    comparisons = (
        _across_lenses(manifest, options, labels) if labels else _across_versions(manifest, options)
    )

    chosen = format_named(options.output)
    # A format a program consumes is written undecorated whatever --color asked for,
    # because the escape sequence would land in the field or in the document.
    colors = palette(options.color if chosen.colored else "never")
    _report_unknown(comparisons)
    chosen.write(Rendering(comparisons, colors, options.object_name))
    return 0


def _report_unknown(comparisons: list[Comparison]) -> None:
    """Say so, on stderr, if either side carries a schema field this tool cannot read.

    A Terraform release that adds a field should not stop the comparison answering;
    it should stop the answer claiming to be complete. On stderr because the answer
    itself is on stdout, and a tab-separated field or a JSON document with a sentence
    in it is worse than no warning at all.
    """
    found: set[str] = set()
    for comparison in comparisons:
        for side in (comparison.left, comparison.right):
            found.update(unknown(side.document))
    if not found:
        return

    # Named without color: this goes beside the error line cli.py writes, which is
    # the one thing on stderr, and a palette chosen for stdout does not govern it.
    print(
        f"note: this Terraform emits schema field(s) tfschema does not read: "
        f"{', '.join(sorted(found))}. The comparison is otherwise complete; "
        f"--format patch shows them.",
        file=sys.stderr,
    )


def _across_versions(manifest: Manifest, options: Options) -> list[Comparison]:
    """One comparison per lens: the matrix, with two inits paying for all of it."""
    if not options.to_version:
        raise DiffError("name two versions, or one version with --across-lenses")

    lenses = requested_lenses(manifest, options.lens)
    cell = cell_for(manifest, options.provider, lenses[0])
    from_version = parse_version(options.from_version, "from")
    to_version = parse_version(options.to_version, "to")

    if not options.no_eligibility_check:
        _require_eligible(cell, (from_version, to_version))

    root = work_root(options.work_root)
    generate = materializer(root)
    from_sides = {
        side.cell.lens: side for side in generate.materialize(cell, from_version, lenses=lenses)
    }
    to_sides = {
        side.cell.lens: side for side in generate.materialize(cell, to_version, lenses=lenses)
    }

    return [
        compare(from_sides[lens], to_sides[lens], object_name=options.object_name)
        for lens in lenses
    ]


def _across_lenses(manifest: Manifest, options: Options, labels: list[str]) -> list[Comparison]:
    """One comparison of one version between two Terraform versions.

    The two labels are passed in rather than read back off the options, because the
    caller has already decided this is the axis being asked about by finding them.
    """
    if options.to_version:
        raise DiffError("--across-lenses compares one version, so name only one")
    if options.lens:
        raise DiffError("--across-lenses names both lenses itself, so --lens has no meaning")

    lenses = tuple(manifest.lens(label) for label in labels)
    if lenses[0] == lenses[1]:
        raise DiffError(f"--across-lenses needs two different Terraform versions, got {lenses[0]}")

    version = parse_version(options.from_version, "from")
    cell = cell_for(manifest, options.provider, lenses[0])
    if not options.no_eligibility_check:
        _require_eligible(cell, (version,))

    sides = materializer(work_root(options.work_root)).materialize(cell, version, lenses=lenses)
    by_lens = {side.cell.lens: side for side in sides}
    return [compare(by_lens[lenses[0]], by_lens[lenses[1]], object_name=options.object_name)]


def _require_eligible(cell: Cell, versions: tuple[Version, ...]) -> None:
    """Refuse a version the registry cannot serve here, before anything downloads.

    A typo costs a second this way rather than 168 megabytes and a Terraform error
    that names a constraint rather than the mistake. Asked of the cell rather than
    the manifest, so that a provider named in full is checked against the registry it
    actually names.
    """
    available = registry_for(cell.registry_host).available_versions(cell.provider.source)
    for version in versions:
        require(available, version, cell.platform)
