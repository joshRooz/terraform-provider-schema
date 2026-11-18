"""The ``export`` and ``versions`` commands: one schema out, and what can be read.

``export`` is the only command that writes a schema to disk. It exists because a
decomposed tree is useful in its own right — browsable, greppable, and consumable by
a tool that wants one file per resource — and because handing a complete document to
something that wants one is a merge away.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from tfschema.color import palette
from tfschema.commands.arguments import (
    PROVIDER_HELP,
    Subcommands,
    add_color_argument,
    add_lens_argument,
    add_manifest_argument,
    add_new_sections_argument,
    add_work_root_argument,
    subcommand,
)
from tfschema.commands.report import report_split
from tfschema.commands.resolve import (
    cell_for,
    manifest_for,
    parse_version,
    provider_for,
    requested_lenses,
    work_root,
)
from tfschema.commands.wiring import materializer, registry_for
from tfschema.eligibility import eligible, ineligibility
from tfschema.split import split


@dataclass(frozen=True)
class Options:
    """What ``export`` was asked for, read off the parsed command line once.

    Eight fields, four of which decide where bytes land, so they are worth having
    the type checker see. ``versions`` reads four and is left to read them
    directly.
    """

    provider: str
    version: str
    out: Path
    manifest: Path | None
    lens: list[str] | None
    work_root: Path | None
    allow_new_sections: bool
    color: str

    @classmethod
    def read(cls, arguments: argparse.Namespace) -> Options:
        return cls(
            provider=arguments.provider,
            version=arguments.version,
            out=arguments.out,
            manifest=arguments.manifest,
            lens=arguments.lens,
            work_root=arguments.work_root,
            allow_new_sections=arguments.allow_new_sections,
            color=arguments.color,
        )


#: Shown under ``tfschema export --help``.
_EXPORT_DESCRIPTION = (
    "Generate the schema and decompose it: sorted keys, two-space indentation, "
    "one trailing newline, so two exports of the same version are byte-identical. "
    "Each lens is written to its own subdirectory, because schema output is a "
    "function of the Terraform version as much as the provider version. "
    "`merge` turns any of those directories back into one document."
)

#: Also shown under ``tfschema export --help``.
_EXPORT_EXAMPLES = """examples:
  # one file per schema object, one subtree per declared lens
  tfschema export aws 6.69.1 --out ./schema

  # one lens, then back to the single document Terraform emitted
  tfschema export random 3.9.1 --out ./schema --lens 1.17
  tfschema merge ./schema/1.17/registry.terraform.io/hashicorp/random

A tree is for the tools that want files: jq, grep, diff --recursive, a policy engine.
To read a change rather than a version, `tfschema diff --format patch` is the answer.
"""

#: Shown under ``tfschema versions --help``.
_VERSIONS_DESCRIPTION = (
    "Lists the versions that can be read on this platform, ascending, and the "
    "count against everything published. Eligibility comes from registry "
    "metadata before anything is downloaded, so platform support is queried "
    "rather than curated: a version with no build for this platform, or one "
    "speaking a plugin protocol Terraform cannot launch, can never be read "
    "here. Use --all to see those and why."
)

#: Also shown under ``tfschema versions --help``.
_VERSIONS_EXAMPLES = """examples:
  # what can be read on this platform, and how many were published
  tfschema versions tls

  # and every version that cannot, each with the reason
  tfschema versions tls --all
"""


def register(subcommands: Subcommands) -> None:
    export = subcommand(
        subcommands,
        "export",
        summary="write one provider version's schema as one file per object",
        description=_EXPORT_DESCRIPTION,
        epilog=_EXPORT_EXAMPLES,
    )
    export.add_argument("provider", help=PROVIDER_HELP)
    export.add_argument("version", help="the provider version to read")
    export.add_argument(
        "--out",
        type=Path,
        required=True,
        metavar="DIR",
        help=(
            "destination. Each lens lands in DIR/<lens>/<registry>/<namespace>/<name>, "
            "and each of those is written whole, so it should be absent or empty"
        ),
    )
    add_manifest_argument(export)
    add_lens_argument(export)
    add_work_root_argument(export)
    add_new_sections_argument(export)
    add_color_argument(export, what="the account of what was written")
    export.set_defaults(handler=_export)

    versions = subcommand(
        subcommands,
        "versions",
        summary="list the published versions of a provider that can be read here",
        description=_VERSIONS_DESCRIPTION,
        epilog=_VERSIONS_EXAMPLES,
    )
    versions.add_argument("provider", help=PROVIDER_HELP)
    add_manifest_argument(versions)
    versions.add_argument(
        "--all",
        dest="show_all",
        action="store_true",
        help="also list the versions that cannot be read here, each with the reason",
    )
    add_color_argument(versions, what="the listing")
    versions.set_defaults(handler=_versions)


def _export(arguments: argparse.Namespace) -> int:
    options = Options.read(arguments)
    manifest = manifest_for(options.manifest)
    lenses = requested_lenses(manifest, options.lens)
    cell = cell_for(manifest, options.provider, lenses[0])
    version = parse_version(options.version, "version")

    colors = palette(options.color)
    sides = materializer(work_root(options.work_root)).materialize(cell, version, lenses=lenses)
    for side in sides:
        destination = options.out / side.cell.directory
        result = split(
            side.document,
            destination,
            side.provenance,
            allow_new_sections=options.allow_new_sections,
        )
        report_split(destination, result, colors)
    return 0


def _versions(arguments: argparse.Namespace) -> int:
    manifest = manifest_for(arguments.manifest)
    provider, host = provider_for(manifest, arguments.provider)
    platform = manifest.defaults.platform
    colors = palette(arguments.color)

    available = registry_for(host).available_versions(provider.source)
    readable = eligible(available, platform)
    # The host as well as the provider: a short name resolves through the manifest,
    # so a run against a private registry otherwise never says which one answered.
    print(
        colors.heading(
            f"{provider.source} at {host}: {len(readable)} of {len(available)} "
            f"readable on {platform}"
        )
    )

    if not arguments.show_all:
        for entry in readable:
            print(f"  {entry.version}")
        return 0

    # One ascending listing rather than the readable ones and then the unreadable
    # ones, because two ascending groups are not in version order and a reader
    # following a provider's history reads it in order. The glyph is what separates
    # them, so the color carries nothing a plain terminal loses.
    for entry in sorted(available, key=lambda candidate: candidate.version):
        reason = ineligibility(entry, platform)
        if reason is None:
            print(f"  {colors.added(f'+ {entry.version}')}")
        else:
            print(f"  {colors.warning(f'- {entry.version}: {reason}')}")
    return 0
