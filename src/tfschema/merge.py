"""Reassemble an exported directory back into one schema document.

The module exists for three reasons, in ascending order of importance.

It keeps a capability. An export decomposes the document, which would otherwise
remove the ability to hand a complete schema to a tool that wants one, so ``merge``
reproduces it on demand.

It is the oracle for the test suite. A merge of a split must equal the input once
normalized, which is what proves the split loses nothing. "Once normalized" is the
honest caveat: keys are sorted on write, so the reassembled document is equivalent
rather than byte-identical.

And it verifies integrity. An exported directory is written whole, so anything in it
that the metadata does not account for means the tree is not what the tooling wrote.
``merge`` therefore refuses to guess rather than silently reading a tree somebody
has edited by hand.
"""

from __future__ import annotations

from pathlib import Path

from tfschema.jsonread import DocumentError, read_json_file
from tfschema.shapes import SINGULAR_SECTIONS
from tfschema.split import METADATA_FILENAME, CellMetadata


def merge(source: Path) -> dict[str, object]:
    """Rebuild the schema document an exported directory was split from."""
    metadata = read_metadata(source)
    verify(source, metadata)

    provider: dict[str, object] = {}
    for section in metadata.sections:
        if section in metadata.empty_sections:
            # Terraform emitted the section as an empty map, and a split writes
            # no directory for one (git could not track it either), so the metadata
            # is the only record that it existed and the only way back to it.
            provider[section] = {}
        elif section in SINGULAR_SECTIONS:
            provider[section] = read_json_file(source / f"{section}.json")
        else:
            provider[section] = {
                path.stem: read_json_file(path)
                for path in sorted((source / section).glob("*.json"))
            }

    return {
        "format_version": metadata.format_version,
        "provider_schemas": {metadata.provenance.address: provider},
    }


def read_metadata(source: Path) -> CellMetadata:
    """Read ``_meta.json``, which is what makes an exported tree self-describing."""
    path = source / METADATA_FILENAME
    if not path.is_file():
        raise DocumentError(
            f"{source} is not an exported schema directory: it has no {METADATA_FILENAME}. "
            "An export writes that file last, so an interrupted export leaves this state."
        )
    return CellMetadata.from_json(read_json_file(path), where=str(path))


def verify(source: Path, metadata: CellMetadata) -> None:
    """Check that the tree holds exactly what the metadata says it holds.

    A hand-maintained file inside an exported directory would be destroyed by the
    next export, which writes the directory whole. Rejecting anything unaccounted for
    is how that rule is enforced rather than merely documented.
    """
    expected_files = {METADATA_FILENAME} | {
        f"{section}.json" for section in metadata.sections if section in SINGULAR_SECTIONS
    }
    expected_directories = {
        section
        for section in metadata.sections
        if section not in SINGULAR_SECTIONS and section not in metadata.empty_sections
    }

    for entry in sorted(source.iterdir()):
        if entry.is_dir():
            if entry.name not in expected_directories:
                raise DocumentError(_unexpected(source, entry, metadata))
            _verify_section(source, entry)
        elif entry.name not in expected_files:
            raise DocumentError(_unexpected(source, entry, metadata))

    for section in sorted(expected_directories):
        if not (source / section).is_dir():
            raise DocumentError(
                f"{source}: the metadata lists the section {section!r} as populated, but no "
                f"{section}/ directory is present"
            )
    for name in sorted(expected_files):
        if not (source / name).is_file():
            raise DocumentError(f"{source}: {name} is listed in the metadata but is missing")


def _verify_section(source: Path, section: Path) -> None:
    contents = sorted(section.iterdir())
    if not contents:
        raise DocumentError(
            f"{source}: {section.name}/ is empty; an empty section is recorded in the "
            "metadata rather than written as a directory"
        )
    for entry in contents:
        if entry.is_dir() or entry.suffix != ".json":
            raise DocumentError(
                f"{source}: {section.name}/{entry.name} is not a schema object file. An "
                "exported directory is written whole, so nothing else may live in it."
            )


def _unexpected(source: Path, entry: Path, metadata: CellMetadata) -> str:
    sections = ", ".join(metadata.sections)
    return (
        f"{source}: {entry.name} is not accounted for by {METADATA_FILENAME}, which lists "
        f"the sections {sections}"
    )
