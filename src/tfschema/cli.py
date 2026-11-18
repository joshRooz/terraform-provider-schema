"""The single command line entry point, used by the Makefile and by the workflows.

One command with subcommands, rather than a script per task, means the automation and
a maintainer at a terminal run the same code path, so a workflow failure is
reproducible locally without reading YAML. It is also the whole interface the
container exposes.

This module decides the exit status and one other thing: whether this run writes
color. That decision has to be made here because ``--help`` prints and exits inside
``parse_args``, so the palette help text is written with must exist before the parser
does. Everything beneath this raises rather than reporting, and each subcommand's
arguments live with the function that reads them, in :mod:`tfschema.commands`.
"""

from __future__ import annotations

import argparse
import platform
import sys
from typing import NoReturn

from tfschema.color import MODES, Palette, palette
from tfschema.commands import REGISTRARS
from tfschema.commands.arguments import Subcommands
from tfschema.commands.helptext import parser_options
from tfschema.errors import TfschemaError
from tfschema.release import tool_version


def main(argv: list[str] | None = None) -> int:
    """Run one subcommand and return its exit status."""
    parser = _build_parser(_help_palette(argv))
    arguments = parser.parse_args(argv)
    try:
        return int(arguments.handler(arguments))
    except TfschemaError as error:
        # Standard error, because standard output is a contract. ``--format json``
        # redirected to a file must hold a document or nothing, never a document with
        # an apology in it, and a failure must be visible on a terminal whose stdout
        # went somewhere else. Which also means the decision about color here is
        # about standard error: a redirected stdout must not silence a failure's
        # color on a terminal that is still showing stderr.
        colors = palette(getattr(arguments, "color", "auto"), sys.stderr)
        print(f"{colors.error('error:')} {error}", file=sys.stderr)
        return 1


def _help_palette(argv: list[str] | None) -> Palette:
    """The color decision for help text, made before argparse can make it.

    ``--help`` prints and exits inside ``parse_args``, so the palette that help text
    is written with has to exist before parsing starts. The scan is deliberately
    tiny: it reads the value of ``--color`` and nothing else, in either spelling
    argparse accepts, and hands an unrecognized one back as ``auto`` so that argparse
    is still the thing that complains about it. Everything else — ``NO_COLOR``,
    ``FORCE_COLOR``, whether standard output is a terminal — is decided by
    :func:`~tfschema.color.palette`, exactly as it is for every other byte.
    """
    words = sys.argv[1:] if argv is None else argv
    mode = "auto"
    for position, word in enumerate(words):
        if word.startswith("--color="):
            mode = word.partition("=")[2]
        elif word == "--color" and position + 1 < len(words):
            mode = words[position + 1]
    return palette(mode if mode in MODES else "auto")


#: What ``tfschema --help`` says. Written out rather than scraped from this module's
#: docstring, which addresses a maintainer where this addresses a user.
_DESCRIPTION = """\
Diff Terraform provider schemas, across a matrix of Terraform versions.

Schema output is a function of both versions: Terraform serializes the plugin's reply
through its own encoder and emits only the fields that Terraform version knows about,
so 36% of AWS's surface is invisible to Terraform 1.7. "What changed in this release"
therefore has one answer per Terraform version, and that matrix is what is reported.

Nothing is stored. Both sides are generated when you ask and discarded afterward.
"""

_EPILOG = """\
examples:
  # what a release changed, through every declared Terraform version
  tfschema diff aws 6.68.0 6.69.1

  # the same, through two named Terraform versions
  tfschema diff random 3.8.0 3.9.1 --lens 1.17 --lens 1.7

  # the other axis: what a newer Terraform exposes, at one provider version
  tfschema diff random 3.9.1 --across-lenses 1.7 1.17

  # every argument a release made mandatory
  tfschema diff aws 6.68.0 6.69.1 --format tsv | awk -F'\\t' '$9=="required_set"'

Every subcommand's --help carries examples of its own, and EXAMPLES.md works the
common questions through with real output.

Reading a schema needs tenv, which installs each Terraform version on demand:
scripts/fetch-tenv.sh, or use the container image, which already has it.
"""


def _build_parser(colors: Palette) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tfschema",
        description=_DESCRIPTION,
        epilog=_EPILOG,
        **parser_options(colors, _EPILOG),
    )
    parser.add_argument(
        "--version",
        action=_PrintVersion,
        nargs=0,
        help="print the tool version and exit",
    )
    group = parser.add_subparsers(dest="subcommand", required=True, metavar="<subcommand>")
    subcommands = Subcommands(group=group, colors=colors)
    for register in REGISTRARS:
        register(subcommands)
    return parser


class _PrintVersion(argparse.Action):
    """Print the version lazily, so resolving it does not cost every other subcommand."""

    def __call__(self, parser: argparse.ArgumentParser, *_: object, **__: object) -> NoReturn:
        print(version_banner())
        parser.exit()


def version_banner() -> str:
    """``tfschema version <semver> <os/arch>``."""
    machine = platform.machine()
    return f"tfschema version {tool_version()} {platform.system().lower()}/{machine}"
