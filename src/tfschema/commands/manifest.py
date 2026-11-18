"""Commands about what is declared: ``validate``, ``lenses`` and ``prepare``.

Named for the file these three are about. :mod:`tfschema.manifest` is the reader that
validates it, and is imported here as ``manifest_reader`` for the same reason it is
everywhere else: the thing it returns is the model, and the module that returns it is
a reader. Inside this module the alias also keeps ``manifest`` meaning what a reader
would expect it to mean here, which is the file on disk.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from tfschema import manifest as manifest_reader
from tfschema import tenv
from tfschema.color import Palette, palette
from tfschema.commands.arguments import (
    Subcommands,
    add_color_argument,
    add_manifest_argument,
    add_work_root_argument,
    subcommand,
)
from tfschema.commands.resolve import manifest_path, work_root
from tfschema.scope import Manifest
from tfschema.terraform import require_executable

#: Shown under ``tfschema validate --help``.
_VALIDATE_DESCRIPTION = (
    "Validate providers.json and print what it declares: the platform, "
    "the registry, the lens matrix a bare invocation compares through, and the "
    "providers addressable by short name. Exits non-zero on anything it will "
    "not accept, naming the offending location."
)

#: Also shown under ``tfschema validate --help``. Both cases a reader meets: the
#: manifest in the current directory, and one named somewhere else.
_VALIDATE_EXAMPLES = """examples:
  # providers.json in the current directory
  tfschema validate

  # one named explicitly, which must exist
  tfschema validate --manifest ./providers.json
"""

#: Shown under ``tfschema lenses --help``.
_LENSES_DESCRIPTION = (
    "One tab-separated 'label<TAB>version' line per declared lens, so a script "
    "can read the pins without parsing JSON. This is exactly the set `prepare` "
    "installs and the set a bare `diff` compares through."
)

#: Also shown under ``tfschema lenses --help``. Tab separated for a script, so the
#: second example is the shape a container build actually uses.
_LENSES_EXAMPLES = """examples:
  # every declared lens, as label and version
  tfschema lenses

  # just the versions, which is what a container build installs
  tfschema lenses | cut -f2
"""

#: Shown under ``tfschema prepare --help``.
_PREPARE_DESCRIPTION = (
    "Installs every declared lens — a Terraform version, used as a reading of a "
    "provider's schema — so the first comparison does not wait for them. A lens "
    "installs itself on demand anyway, which makes this purely a way to warm a "
    "container volume or a cold machine in one step. It also checks the work root "
    "can execute programs, which is where the error that costs an hour to diagnose "
    "otherwise appears."
)

#: Also shown under ``tfschema prepare --help``. The container case is the reason this
#: command exists, so it is the example.
_PREPARE_EXAMPLES = """examples:
  # install the declared lenses here, and check this work root can execute them
  tfschema prepare

  # warm a volume once, so no later comparison waits for a Terraform download
  docker run --rm --volume tfschema-work:/work ghcr.io/joshrooz/tfschema prepare
"""


def register(subcommands: Subcommands) -> None:
    validate = subcommand(
        subcommands,
        "validate",
        summary="validate the manifest and show what it declares",
        description=_VALIDATE_DESCRIPTION,
        epilog=_VALIDATE_EXAMPLES,
    )
    add_manifest_argument(validate)
    add_color_argument(validate, what="what the manifest declares")
    validate.set_defaults(handler=_validate)

    lenses = subcommand(
        subcommands,
        "lenses",
        summary="print the declared lenses, one label and version per line",
        description=_LENSES_DESCRIPTION,
        epilog=_LENSES_EXAMPLES,
    )
    add_manifest_argument(lenses)
    # No --color: two tab-separated fields per line exist for a script to read, and
    # an escape sequence in one would land in the field.
    lenses.set_defaults(handler=_lenses)

    prepare = subcommand(
        subcommands,
        "prepare",
        summary="install every declared lens ahead of time",
        description=_PREPARE_DESCRIPTION,
        epilog=_PREPARE_EXAMPLES,
    )
    add_manifest_argument(prepare)
    add_work_root_argument(prepare)
    add_color_argument(prepare, what="the status lines")
    prepare.set_defaults(handler=_prepare)


def _validate(arguments: argparse.Namespace) -> int:
    path = manifest_path(arguments.manifest)
    report(manifest_reader.load(path), path, palette(arguments.color))
    return 0


def _lenses(arguments: argparse.Namespace) -> int:
    for lens in manifest_reader.load(manifest_path(arguments.manifest)).lenses:
        print(f"{lens.label}\t{lens.version}")
    return 0


def _prepare(arguments: argparse.Namespace) -> int:
    # These three are about the manifest itself, so for them a missing one is an
    # error rather than a state of the world: there is nothing to validate, nothing
    # to list, and nothing to install ahead of time.
    manifest = manifest_reader.load(manifest_path(arguments.manifest))
    root = work_root(arguments.work_root)
    require_executable(root)
    colors = palette(arguments.color)

    tenv_root = tenv.root(root)
    for lens in manifest.lenses:
        tenv.install(lens, tenv_root)
        print(colors.added(f"lens {lens.label}: terraform {lens.version} ready"))
    print(colors.quiet(f"{len(manifest.lenses)} lens(es) installed under {tenv_root}"))
    return 0


def report(manifest: Manifest, path: Path, colors: Palette) -> None:
    """What the manifest declares, in the order a reader asks about it."""
    print(colors.heading(f"{path}: valid, layout version {manifest.layout_version}"))
    print(f"  platform {manifest.defaults.platform}, registry {manifest.defaults.registry_host}")

    print(f"  {colors.label(f'default lens matrix ({len(manifest.lenses)}):')}")
    for lens in manifest.lenses:
        default = " (default where one lens is wanted)" if lens is manifest.default_lens else ""
        print(f"    {lens.label:<6} terraform {lens.version}{colors.quiet(default)}")
    print(colors.quiet("    any other Terraform version can be named with --lens"))

    print(f"  {colors.label(f'providers ({len(manifest.providers)}):')}")
    for provider in manifest.providers:
        print(f"    {provider.name:<8} {provider.source}")
