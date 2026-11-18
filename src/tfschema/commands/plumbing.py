"""Plumbing: ``split`` and ``merge``, the two shapes of a schema document.

These take a document that already exists on disk, which is what makes them useful
for a document produced some other way — by hand, by an earlier export, or by
``terraform providers schema -json`` run directly. ``tfschema export`` is the same
split with the generation attached.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

from tfschema.color import palette
from tfschema.commands.arguments import (
    Subcommands,
    add_color_argument,
    add_new_sections_argument,
    subcommand,
)
from tfschema.commands.report import report_split
from tfschema.commands.resolve import parse_version
from tfschema.jsonread import DocumentError, read_json_file, read_mapping, require_mapping
from tfschema.merge import merge
from tfschema.split import Provenance, split


@dataclass(frozen=True)
class SplitOptions:
    """What ``split`` was asked for, read off the parsed command line once.

    ``merge`` reads one argument and needs no record for it.
    """

    document: Path
    out: Path
    provider_version: str
    terraform_version: str
    address: str | None
    allow_new_sections: bool
    color: str

    @classmethod
    def read(cls, arguments: argparse.Namespace) -> SplitOptions:
        return cls(
            document=arguments.document,
            out=arguments.out,
            provider_version=arguments.provider_version,
            terraform_version=arguments.terraform_version,
            address=arguments.address,
            allow_new_sections=arguments.allow_new_sections,
            color=arguments.color,
        )


#: Shown under ``tfschema split --help``.
_SPLIT_DESCRIPTION = (
    "The decomposition on its own, over a document that already exists: use "
    "`export` to generate one and decompose it in a single step. Keys are "
    "sorted, indentation is two spaces and every file ends in one newline, so "
    "the bytes are deterministic. Object names come from provider code, so they "
    "are validated and checked for case-insensitive collisions before any file "
    "is created. The destination is written whole and should be absent or empty."
)

#: Shown under ``tfschema merge --help``.
_MERGE_DESCRIPTION = (
    "Rebuild the document an export was split from, and write it to standard "
    "output. Keys were sorted on write, so the result is equivalent to the "
    "original rather than byte-identical. Anything in the directory that "
    "_meta.json does not account for is refused rather than guessed at, which "
    "makes this an integrity check as well as a convenience."
)

#: Also shown under ``tfschema split --help``. A document from a directory you already
#: have is the case these two exist for, so that is the example.
_SPLIT_EXAMPLES = """examples:
  # a document you generated yourself, decomposed into one file per object
  terraform providers schema -json > schema.json
  tfschema split schema.json --out ./schema \\
    --provider-version 3.9.1 --terraform-version 1.17.2

`tfschema export` is this with the generation attached, and needs no Terraform of
your own. --out is written whole and should be absent or empty.
"""

#: Also shown under ``tfschema merge --help``.
_MERGE_EXAMPLES = """examples:
  # the document an export was split from, on standard output
  tfschema merge ./schema/1.17/registry.terraform.io/hashicorp/random

  # the argument is the level holding _meta.json, not the root of an export
  tfschema merge ./schema/1.17/registry.terraform.io/hashicorp/random | jq .format_version
"""


def register(subcommands: Subcommands) -> None:
    split_command = subcommand(
        subcommands,
        "split",
        summary="explode a schema document into one file per schema object",
        description=_SPLIT_DESCRIPTION,
        epilog=_SPLIT_EXAMPLES,
    )
    split_command.add_argument(
        "document", type=Path, help="a file holding `terraform providers schema -json` output"
    )
    split_command.add_argument(
        "--out", type=Path, required=True, metavar="DIR", help="destination directory"
    )
    split_command.add_argument(
        "--provider-version",
        required=True,
        metavar="VERSION",
        help="the provider version this document describes; the document itself does not carry it",
    )
    split_command.add_argument(
        "--terraform-version",
        required=True,
        metavar="VERSION",
        help="the Terraform version that produced it, which determines what is visible",
    )
    split_command.add_argument(
        "--address",
        metavar="ADDRESS",
        help=(
            "the fully qualified provider address to extract, for example "
            "registry.terraform.io/hashicorp/aws (default: the only one the document "
            "describes, which is the normal case)"
        ),
    )
    add_new_sections_argument(split_command)
    add_color_argument(split_command, what="the account of what was written")
    split_command.set_defaults(handler=_split)

    merge_command = subcommand(
        subcommands,
        "merge",
        summary="reassemble an exported directory into one schema document on standard output",
        description=_MERGE_DESCRIPTION,
        epilog=_MERGE_EXAMPLES,
    )
    # No --color: merge writes a schema document to standard output, and a document
    # with an escape sequence in it is not a document.
    merge_command.add_argument(
        "directory",
        type=Path,
        help="one exported directory: the level holding _meta.json and the section directories",
    )
    merge_command.set_defaults(handler=_merge)


def _split(arguments: argparse.Namespace) -> int:
    options = SplitOptions.read(arguments)
    document = read_json_file(options.document)
    address = options.address or _sole_address(document, options.document)
    provenance = Provenance(
        address=address,
        provider_version=parse_version(options.provider_version, "--provider-version"),
        terraform_version=parse_version(options.terraform_version, "--terraform-version"),
    )

    result = split(document, options.out, provenance, allow_new_sections=options.allow_new_sections)
    report_split(options.out, result, palette(options.color))
    return 0


def _merge(arguments: argparse.Namespace) -> int:
    print(json.dumps(merge(arguments.directory), indent=2, sort_keys=True, ensure_ascii=False))
    return 0


def _sole_address(document: object, path: Path) -> str:
    """Infer the provider address when a document describes exactly one provider.

    A generated document describes a single-provider configuration, so this is the
    normal case; anything else has to be named rather than chosen arbitrarily.

    A document with no ``provider_schemas`` object in it is malformed rather than
    merely plural, and is described as malformed: counting its providers as zero and
    offering ``--address`` invites a flag that cannot help, because naming an address
    in a document that has no map to look it up in fails in the splitter anyway. The
    shape is therefore read with the readers the splitter itself uses, so the
    complaint is about the document rather than about the command line.
    """
    root = read_mapping(
        document, str(path), required={"provider_schemas"}, optional={"format_version"}
    )
    schemas = require_mapping(root["provider_schemas"], f"{path}.provider_schemas")
    addresses = sorted(str(key) for key in schemas)
    if len(addresses) == 1:
        return addresses[0]
    found = ", ".join(addresses) or "none"
    raise DocumentError(
        f"{path} describes {len(addresses)} providers ({found}); name one with --address"
    )
