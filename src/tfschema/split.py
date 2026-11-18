"""Explode one schema document into one file per schema object.

A single ``terraform providers schema -json`` document for the AWS provider is 112
megabytes, and 3,345 schema objects. Decomposed, it becomes one small file per
object, of which a typical release changes 29 — which is what turns "what did this
release change" from a diff nobody can read into a list.

The decomposition is also how a comparison is rendered. :func:`decompose` does it in
memory, which is the path a diff takes; :func:`split` writes the result to disk,
which is the path ``tfschema export`` takes.

Two properties are load-bearing and both are enforced here rather than trusted.

**The bytes are deterministic.** Keys are sorted, indentation is two spaces, and
every file ends with exactly one newline. Sorting is not cosmetic: Terraform emits
map keys sorted but structure fields in declaration order, so a Terraform release
that reordered a structure field would otherwise rewrite every file of an export.
The documented consequence is that a reassembled document is normalized rather than
byte-identical to the original.

**Nothing reaches the filesystem until every name is validated.** Object names come
from third-party provider code, so they are planned and checked first and written
second, which is why the decomposition and the write are separate functions.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from tfschema.jsonread import DocumentError, read_mapping, require_mapping
from tfschema.semver import Version

#: Describes the tree it sits in, so an export explains itself and a change in
#: Terraform's output format is one visible line rather than a silent rewrite.
METADATA_FILENAME = "_meta.json"

#: The layout written by ``tfschema export``, recorded in each tree's metadata file
#: so that a future reorganization is a detectable event rather than a silent mixture
#: of two shapes in one directory. Owned here because this is the module that writes
#: the tree; the manifest's own schema version is a different number that happens to
#: agree, in :mod:`tfschema.manifest`.
LAYOUT_VERSION = 1

#: Sections Terraform is known to emit, measured by capturing one provider binary
#: under every Terraform minor release from 1.6 to 1.17. A section is not merely
#: additive data: each one appeared at a specific Terraform version, so an older
#: lens is a narrower view of the same provider.
KNOWN_SECTIONS = frozenset(
    {
        "provider",
        "resource_schemas",
        "data_source_schemas",
        "functions",  # Terraform 1.8
        "ephemeral_resource_schemas",  # 1.10
        "resource_identity_schemas",  # 1.12
        "list_resource_schemas",  # 1.14
        "action_schemas",  # 1.14
    }
)

#: The one section that holds a single schema rather than a map of named ones, so it
#: becomes ``provider.json`` beside the section directories.
SINGULAR_SECTIONS = frozenset({"provider"})

#: An allowlist, because these names become file names in an export. It excludes
#: every character that is illegal or special on a Windows filesystem, path
#: separators, and a leading dot.
_OBJECT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

#: One AWS resource, ``aws_wafv2_web_acl_rule``, is legitimately 27.5 megabytes: the
#: recursive WAFv2 rule statement structure expanded to a fixed depth. A tight cap
#: would therefore reject every AWS export, so an unusual size is reported and only
#: an implausible one fails.
WARN_FILE_BYTES = 4 * 1024 * 1024
FAIL_FILE_BYTES = 64 * 1024 * 1024

#: How many of a populated destination's entries the warning names before counting
#: the rest. Enough to recognize an earlier export, short enough to stay one line.
_STALE_NAMES_SHOWN = 3


@dataclass(frozen=True)
class Provenance:
    """Which reading this is: the provider address and the two versions behind it.

    The schema document Terraform emits carries neither version, so provenance is
    supplied by the caller and recorded. They are the same three facts an export
    writes into ``_meta.json`` and a diff prints in its heading.
    """

    address: str
    provider_version: Version
    terraform_version: Version


@dataclass(frozen=True)
class CellMetadata:
    """The contents of ``_meta.json``: what this tree is and how it was produced.

    ``sections`` and ``empty_sections`` together preserve a distinction a directory
    tree cannot hold. Terraform may emit a section as an empty map, and an export
    writes no directory for one (nor could git track an empty directory, for anyone
    committing a tree), so without the second list a ``merge`` could not tell a
    provider with no functions from one the lens never asked about.
    """

    provenance: Provenance
    format_version: str
    sections: tuple[str, ...]
    empty_sections: tuple[str, ...]
    layout_version: int = LAYOUT_VERSION

    def to_json(self) -> dict[str, object]:
        return {
            "layout_version": self.layout_version,
            "provider": self.provenance.address,
            "provider_version": str(self.provenance.provider_version),
            "terraform_version": str(self.provenance.terraform_version),
            "format_version": self.format_version,
            "sections": list(self.sections),
            "empty_sections": list(self.empty_sections),
        }

    @classmethod
    def from_json(cls, value: object, where: str = METADATA_FILENAME) -> CellMetadata:
        obj = read_mapping(
            value,
            where,
            required={
                "layout_version",
                "provider",
                "provider_version",
                "terraform_version",
                "format_version",
                "sections",
                "empty_sections",
            },
        )
        layout_version = obj["layout_version"]
        if layout_version != LAYOUT_VERSION:
            raise DocumentError(
                f"{where} declares layout_version {layout_version!r}, but this tooling "
                f"reads layout_version {LAYOUT_VERSION}"
            )
        return cls(
            provenance=Provenance(
                address=_text(obj, "provider", where),
                provider_version=Version.parse(_text(obj, "provider_version", where)),
                terraform_version=Version.parse(_text(obj, "terraform_version", where)),
            ),
            format_version=_text(obj, "format_version", where),
            sections=_names(obj, "sections", where),
            empty_sections=_names(obj, "empty_sections", where),
            layout_version=LAYOUT_VERSION,
        )


@dataclass(frozen=True)
class SplitResult:
    """What a split wrote."""

    metadata: CellMetadata
    #: Every written file, relative to the cell directory, in write order.
    files: tuple[PurePosixPath, ...]
    #: Conditions a maintainer should see but which do not invalidate the export.
    warnings: tuple[str, ...]

    @property
    def object_count(self) -> int:
        return len(self.files) - 1  # every file but the metadata is a schema object


def split(
    document: object,
    destination: Path,
    provenance: Provenance,
    *,
    allow_new_sections: bool = False,
) -> SplitResult:
    """Write one provider's schema into ``destination`` as one file per object.

    ``destination`` is expected to be absent or empty, and is written whole, so an
    export is never a mixture of two versions. A destination that is neither is
    warned about rather than refused: the write itself is well defined, and a caller
    who knows the directory is theirs is not wrong.
    """
    planned, metadata = decompose(document, provenance, allow_new_sections=allow_new_sections)

    warnings: list[str] = []
    # Read before anything is written, because afterward every destination is
    # populated and the question cannot be asked again.
    populated = _populated_destination(destination)
    if populated is not None:
        warnings.append(populated)
    written: list[PurePosixPath] = []
    for relative, value in planned.items():
        size = _write_json(destination, relative, value)
        written.append(relative)
        if size > FAIL_FILE_BYTES:
            raise DocumentError(
                f"{relative} is {size} bytes, beyond the {FAIL_FILE_BYTES} byte ceiling; "
                "this is implausible for a schema object and suggests a malformed document"
            )
        if size > WARN_FILE_BYTES:
            warnings.append(f"{relative} is unusually large at {size} bytes")

    # The metadata file is written last, so an interrupted split leaves a tree that
    # fails validation rather than one that looks complete.
    metadata_path = PurePosixPath(METADATA_FILENAME)
    _write_json(destination, metadata_path, metadata.to_json())
    written.append(metadata_path)

    return SplitResult(metadata=metadata, files=tuple(written), warnings=tuple(warnings))


def _populated_destination(destination: Path) -> str | None:
    """What is already in ``destination``, if anything, worded as a warning.

    A split writes the files it planned and removes nothing, so an earlier export of
    a different version leaves its objects behind. Where they land decides what
    happens next, and the quiet outcome is the worse one: a stale section directory
    is refused by ``merge``, which reads the section list out of ``_meta.json``, but a
    stale object inside a section the new export also writes is caught nowhere — the
    metadata names sections and not objects, so the merge globs the directory and
    reads the leftover back as this version's own. Splitting ``random`` 3.9.1 then
    3.8.0 into one directory merges to a document declaring ``provider_version
    3.8.0`` that carries 3.9.1's ephemeral ``random_bytes`` regardless. Nothing
    downstream will mention it, which is what earns this a line of output.

    An absent destination, an empty one, and one that is not a directory at all are
    all silent here: the first two are the documented case, and the third fails in
    the write with a message about the path rather than about tidiness.
    """
    try:
        existing = sorted(entry.name for entry in destination.iterdir())
    except (FileNotFoundError, NotADirectoryError):
        return None
    if not existing:
        return None

    shown = ", ".join(existing[:_STALE_NAMES_SHOWN])
    if len(existing) > _STALE_NAMES_SHOWN:
        shown += f", and {len(existing) - _STALE_NAMES_SHOWN} more"
    return (
        f"{destination} was not empty ({shown}); the tree is written whole, so an object "
        "an earlier export left behind is still here and merge will read it back as part "
        "of this one"
    )


def decompose(
    document: object,
    provenance: Provenance,
    *,
    allow_new_sections: bool = False,
) -> tuple[dict[PurePosixPath, object], CellMetadata]:
    """Validate the document and return one entry per schema object, plus metadata.

    Public because this is the decomposition itself, independent of whether anything
    is written: a diff renders from two of these and never touches the filesystem.
    """
    root = read_mapping(
        document, "the schema document", required={"format_version", "provider_schemas"}
    )
    format_version = _text(root, "format_version", "the schema document")
    schemas = require_mapping(root["provider_schemas"], "provider_schemas")
    address = provenance.address
    if address not in schemas:
        found = ", ".join(sorted(schemas)) or "none"
        raise DocumentError(
            f"the schema document does not describe {address}; it describes: {found}"
        )

    provider_schema = require_mapping(schemas[address], f"provider_schemas[{address!r}]")
    _reject_unknown_sections(provider_schema, allow_new_sections=allow_new_sections)

    writes: list[tuple[PurePosixPath, object]] = []
    empty: list[str] = []
    for section in sorted(provider_schema):
        value = provider_schema[section]
        if section in SINGULAR_SECTIONS:
            writes.append((PurePosixPath(f"{section}.json"), value))
            continue
        objects = require_mapping(value, f"provider_schemas[{address!r}].{section}")
        if not objects:
            empty.append(section)
            continue
        writes.extend(_section_writes(section, objects))

    metadata = CellMetadata(
        provenance=provenance,
        format_version=format_version,
        sections=tuple(sorted(provider_schema)),
        empty_sections=tuple(empty),
    )
    return dict(writes), metadata


def _section_writes(
    section: str, objects: Mapping[str, object]
) -> list[tuple[PurePosixPath, object]]:
    """One write per named object, with every name checked before any is used."""
    writes: list[tuple[PurePosixPath, object]] = []
    seen: dict[str, str] = {}
    for name in sorted(objects):
        _reject_hostile_name(name, section)
        # A case-insensitive filesystem would silently overwrite one with the other.
        previous = seen.setdefault(name.lower(), name)
        if previous != name:
            raise DocumentError(
                f"{section} contains {name!r} and {previous!r}, which collide on a "
                "case-insensitive filesystem"
            )
        writes.append((PurePosixPath(section) / f"{name}.json", objects[name]))
    return writes


def _reject_unknown_sections(
    provider_schema: Mapping[str, object], *, allow_new_sections: bool
) -> None:
    """Refuse a section this tooling has never seen, unless told to accept it.

    A brand-new schema category would otherwise be dropped silently, which is the one
    failure nothing here can detect after the fact.
    """
    unknown = sorted(set(provider_schema) - KNOWN_SECTIONS)
    if unknown and not allow_new_sections:
        raise DocumentError(
            f"the schema document contains unrecognized section(s) {', '.join(unknown)}. "
            "Terraform has probably added a schema category; re-run with "
            "allow_new_sections once the new section has been reviewed."
        )
    for section in unknown:
        if not _OBJECT_NAME.match(section):
            raise DocumentError(f"the section name {section!r} is not usable as a directory name")


def _reject_hostile_name(name: str, section: str) -> None:
    if not _OBJECT_NAME.match(name):
        raise DocumentError(
            f"{section} contains the object name {name!r}, which is not a plain file name. "
            "Object names come from provider code and are never used unvalidated."
        )


def _write_json(destination: Path, relative: PurePosixPath, value: object) -> int:
    """Write one deterministic JSON file and return its size in bytes."""
    # Checked again here, independently of name validation, because this is the only
    # function in the package that creates a file from a third-party name.
    if relative.is_absolute() or ".." in relative.parts:
        raise DocumentError(f"refusing to write outside the cell directory: {relative}")

    path = destination / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    text = encode(value)
    path.write_text(text, encoding="utf-8", newline="\n")
    return len(text.encode("utf-8"))


def encode(value: object) -> str:
    """One schema object as deterministic JSON text, ending in a single newline.

    The single definition of those bytes. A diff renders the same text a file would
    hold, so what is read on screen is what an export writes.
    """
    # ensure_ascii is off so that a description reads as itself rather than as escape
    # sequences; the encoding is pinned explicitly at every write instead.
    return json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _text(obj: Mapping[str, object], key: str, where: str) -> str:
    value = obj[key]
    if not isinstance(value, str) or not value:
        raise DocumentError(f"{where}.{key} must be a non-empty string, got {value!r}")
    return value


def _names(obj: Mapping[str, object], key: str, where: str) -> tuple[str, ...]:
    value = obj[key]
    if not isinstance(value, list) or not all(isinstance(entry, str) for entry in value):
        raise DocumentError(f"{where}.{key} must be a list of strings, got {value!r}")
    return tuple(value)
