"""What a subcommand declares: the parser factory, and the flags more than one shares.

An argument definition belongs next to the function that reads it, and this module is
the exception that keeps that rule honest: a flag two subcommands accept has to mean
the same thing in both. ``--lens`` had already drifted into two descriptions of one
behavior, one of which forgot to mention that an undeclared version installs itself.

Nothing here reads a parsed namespace; that is :mod:`tfschema.commands.resolve`.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from tfschema.color import MODES, Palette
from tfschema.commands.helptext import parser_options
from tfschema.manifest import DEFAULT_MANIFEST
from tfschema.terraform import WORK_ROOT_VARIABLE

#: What the ``provider`` argument accepts, written once so three subcommands cannot
#: describe it differently. A short name needs a manifest; an address does not.
PROVIDER_HELP = (
    "a provider: a short name the manifest declares, such as aws, or an address that "
    "needs no manifest, such as hashicorp/aws or registry.example.com/acme/thing"
)


@dataclass(frozen=True)
class Subcommands:
    """Where a subcommand registers itself, and how its help text is colored.

    One record rather than two arguments because a registrar needs both and neither
    without the other: the palette is spent building a parser, which is the only
    thing the group is for. ``--help`` prints and exits during parsing, so the
    decision has to be made before the parser exists — :func:`tfschema.cli.main` is
    where it is made, and this is how it reaches the nine parsers that use it.
    """

    group: argparse._SubParsersAction[argparse.ArgumentParser]
    colors: Palette


def subcommand(
    subcommands: Subcommands,
    name: str,
    *,
    summary: str,
    description: str,
    epilog: str | None = None,
) -> argparse.ArgumentParser:
    """One subparser, and the single place help formatting is decided.

    ``summary`` is argparse's one-line ``help``, spelled differently only because
    ``help`` is a builtin and this package does not shadow those.

    A raw formatter used to be chosen here whenever there was an epilog to protect:
    the examples in one are commands a reader copies, and re-wrapping them breaks
    them. It also switched off the wrapping of the description, which nothing wanted.
    :mod:`tfschema.commands.helptext` does both halves properly, and is handed the
    epilog so it knows which text to leave alone, and the palette so help text is
    colored by the same decision as everything else this tool writes.
    """
    return subcommands.group.add_parser(
        name,
        help=summary,
        description=description,
        epilog=epilog,
        **parser_options(subcommands.colors, epilog),
    )


def add_color_argument(parser: argparse.ArgumentParser, *, what: str, note: str = "") -> None:
    """``--color``, for every command that writes something a person reads.

    One definition because it is one decision: the mode named here is the first of
    the four controls :mod:`tfschema.color` consults, whichever command was asked.
    ``what`` names the output in the command's own terms, because a reader wants to
    know what would change; ``note`` carries anything else that command has to say.
    """
    parser.add_argument(
        "--color",
        dest="color",
        choices=MODES,
        default="auto",
        help=(
            f"color {what}. auto colors only when standard output is a terminal, "
            "so a redirect or a pipe gets plain text; NO_COLOR and FORCE_COLOR are "
            f"honored too (default: auto){note}"
        ),
    )


def add_manifest_argument(parser: argparse.ArgumentParser) -> None:
    """``--manifest``, defined once so every subcommand documents it identically."""
    parser.add_argument(
        "--manifest",
        type=Path,
        default=None,
        metavar="PATH",
        help=(
            "path to the manifest, which must exist if it is named here (default: "
            f"{DEFAULT_MANIFEST} in the current directory, if there is one; a command "
            "that names its provider in full and its Terraform version exactly needs "
            "no manifest)"
        ),
    )


def add_work_root_argument(parser: argparse.ArgumentParser) -> None:
    """``--work-root``, for every subcommand that runs Terraform."""
    parser.add_argument(
        "--work-root",
        type=Path,
        metavar="DIR",
        help=(
            "where installed Terraform versions, the provider plugin cache and each "
            "working directory live. Must be writable and executable, because a "
            f"provider plugin is a downloaded executable (default: ${WORK_ROOT_VARIABLE}, "
            "else .tfschema-work here)"
        ),
    )


def add_lens_argument(parser: argparse.ArgumentParser) -> None:
    """``--lens``, for every subcommand that reads a schema through one.

    One definition because the behavior is one behavior: a version that is not
    declared installs itself, whichever subcommand asked for it.
    """
    parser.add_argument(
        "--lens",
        action="append",
        default=None,
        metavar="VERSION",
        help=(
            "a Terraform version, or a declared label such as 1.17. Repeatable, or "
            "comma separated; any version works, declared or not, and installs itself "
            "on first use (default: every lens the manifest declares)"
        ),
    )


def add_new_sections_argument(parser: argparse.ArgumentParser) -> None:
    """``--allow-new-sections``, for the two subcommands that write a tree."""
    parser.add_argument(
        "--allow-new-sections",
        action="store_true",
        help=(
            "accept a schema section this tooling has not seen before. Refused by "
            "default, because a brand-new schema category would otherwise be written "
            "out with no indication that nothing here understands it"
        ),
    )
