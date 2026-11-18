"""Materializing one side of a comparison: generate, then validate.

Both verbs matter, and in that order. This is the one place that story is told, and
the other callers point here. The old scripts ran
``terraform providers schema -json | jq > schemas/aws.json``, which truncates the
destination before the generator runs and never inspects the result; that alone
explains the zero-byte schema file it once produced. Nothing here writes anywhere
until the document has been checked for being non-empty, parseable, and about the
provider that was asked for.

Nothing is stored. A materialized side is a document in memory plus the provenance
needed to describe it, and the working directory it came from is removed on the way
out. For AWS that avoids writing 89 megabytes of exploded tree per side, which only
``tfschema export`` has any reason to do.

One provider version is initialized once and read through every lens. Materializing
the unpacked provider is the expensive part — 706 megabytes and about eleven seconds
for AWS, cold or warm — and a provider binary depends on the provider version alone,
so a matrix of lenses costs no more than a single one.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from tfschema.errors import TfschemaError
from tfschema.scope import Cell, Lens
from tfschema.semver import Version
from tfschema.split import Provenance
from tfschema.terraform import SchemaGenerator, workspace

#: How a lens becomes something that can run Terraform. Injected so that the tests
#: exercise the real pipeline against a fixture rather than a 168 megabyte download,
#: and so that an undeclared lens is resolved by the same path as a declared one.
LensResolver = Callable[[Lens], SchemaGenerator]


class MaterializeError(TfschemaError, RuntimeError):
    """A schema could not be produced, or what was produced must not be trusted."""


@dataclass(frozen=True)
class Material:
    """One provider version, read through one lens: a side of a comparison."""

    cell: Cell
    version: Version
    #: The whole ``terraform providers schema -json`` document, as parsed.
    document: object
    #: What Terraform reported about itself, which is the exact patch of the lens.
    terraform_version: Version

    @property
    def provenance(self) -> Provenance:
        """What an export records about where this tree came from."""
        return Provenance(
            address=self.cell.provider_address,
            provider_version=self.version,
            terraform_version=self.terraform_version,
        )

    def __str__(self) -> str:
        return f"{self.cell.label} {self.version}"


@dataclass(frozen=True)
class Materializer:
    """The environment a generation runs in: one work root, one way to find a lens."""

    work_root: Path
    resolve: LensResolver

    def materialize(
        self, cell: Cell, version: Version, *, lenses: Iterable[Lens]
    ) -> tuple[Material, ...]:
        """Read one provider version through each lens, initializing once.

        The cell names the provider and ``lenses`` names the matrix to read it
        through. The cells returned differ from the one passed in only by lens.
        """
        wanted = tuple(lenses)
        source = cell.provider.source
        with workspace(self.work_root, source, version) as directory:
            # The newest lens initializes and the older ones read its directory. A
            # dump by an older Terraform against a directory a newer one initialized
            # was verified byte-identical to one that older Terraform initialized.
            newest = max(wanted, key=lambda lens: lens.version)
            initializer = self.resolve(newest)
            initializer.init(directory)

            report = initializer.report(directory)
            _verify_platform(report.platform, cell)
            _verify_resolution(report.provider_selections, cell, version)

            return tuple(self._read(cell.with_lens(lens), version, directory) for lens in wanted)

    def _read(self, cell: Cell, version: Version, directory: Path) -> Material:
        terraform = self.resolve(cell.lens)
        report = terraform.report(directory)
        if report.terraform_version != cell.lens.version:
            raise MaterializeError(
                f"the binary for lens {cell.lens.label} reports Terraform "
                f"{report.terraform_version}, but {cell.lens.version} was asked for. A lens is "
                "a content axis, so reading through the wrong one would answer a different "
                "question than the one posed."
            )
        return Material(
            cell=cell,
            version=version,
            document=self._generate(cell, directory, terraform),
            terraform_version=report.terraform_version,
        )

    def _generate(self, cell: Cell, directory: Path, terraform: SchemaGenerator) -> object:
        """Dump the schema and climb the validation ladder before returning it."""
        destination = directory / f"schema-{cell.lens.label}.json"
        terraform.providers_schema(directory, destination)

        if destination.stat().st_size == 0:
            raise MaterializeError(
                f"terraform produced an empty schema document for {cell.label}, so there "
                "is nothing to compare. Check that the work root is writable and has "
                "space, then run it again."
            )
        try:
            document = json.loads(destination.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise MaterializeError(
                f"the schema document for {cell.label} is not valid JSON: {error}"
            ) from error

        schemas = document.get("provider_schemas") if isinstance(document, dict) else None
        if not isinstance(schemas, dict) or cell.provider_address not in schemas:
            # Measured: this command exits zero in an uninitialized directory and
            # emits {"format_version": "1.0"} with no provider schemas at all, so
            # checking the exit status is not enough.
            found = ", ".join(sorted(schemas)) if isinstance(schemas, dict) else "nothing"
            raise MaterializeError(
                f"the schema document does not describe {cell.provider_address}; it "
                f"describes: {found}"
            )
        return document


def _verify_platform(platform: str, cell: Cell) -> None:
    if platform != cell.platform:
        raise MaterializeError(
            f"this host is {platform} but eligibility was filtered against {cell.platform}, so "
            "the versions offered are not the ones that can actually be read here. Remove "
            "defaults.platform from the manifest to use this host."
        )


def _verify_resolution(selections: dict[str, Version], cell: Cell, version: Version) -> None:
    """Assert the constraint resolved to the version that was asked for."""
    resolved = selections.get(cell.provider_address)
    if resolved is None:
        raise MaterializeError(
            f"terraform resolved no version for {cell.provider_address}; it selected "
            f"{', '.join(sorted(selections)) or 'nothing'}"
        )
    if resolved != version:
        raise MaterializeError(
            f"{cell.label} asked for {version} but terraform resolved {resolved}; a constraint "
            "that silently resolves elsewhere must be caught rather than reported as an answer"
        )
