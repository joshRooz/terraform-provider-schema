"""Turning a parsed command line into the model it named.

A subcommand's handler reads its own options off the parsed command line: strings,
paths and flags. Everything below it works in lenses, providers and cells. This is
the one place that conversion happens, so that "a short name means the manifest, an
address means itself" is one answer rather than one per subcommand.

Each function here takes the values it needs rather than the namespace they came
from, which is what lets a handler's options be a checked record instead of a bag of
``Any``.

Nothing here reads a file other than the manifest, and nothing here constructs a
seam's implementation; that is :mod:`tfschema.commands.wiring`.
"""

from __future__ import annotations

from pathlib import Path

from tfschema import manifest as manifest_reader
from tfschema.jsonread import DocumentError
from tfschema.manifest import DEFAULT_MANIFEST
from tfschema.scope import Cell, Lens, Manifest, ProviderSpec
from tfschema.semver import Version, parse_at
from tfschema.terraform import default_work_root


def parse_version(text: str, flag: str) -> Version:
    """Parse a version from the command line, naming the flag that carried it.

    The shared reader with this layer's error bound to it: ``semver`` is the bottom
    layer and must not learn to depend on JSON document errors in order to report
    one, so the type it should raise is handed to it from here.
    """
    return parse_at(text, flag, DocumentError)


def work_root(chosen: Path | None) -> Path:
    """The work root a command should use, honoring the flag then the environment.

    The flag's value is passed in rather than read off a namespace: a command that
    does not declare ``--work-root`` has no business asking for one, and argparse
    saying so is better than a defensive ``getattr`` defaulting it quietly.
    """
    return chosen or default_work_root()


def manifest_path(chosen: Path | None) -> Path:
    """Where the manifest is, for the commands that are about the manifest itself."""
    return chosen or DEFAULT_MANIFEST


def manifest_for(chosen: Path | None) -> Manifest:
    """The declared defaults, if there are any to read.

    A path named with ``--manifest`` must exist, because asking for a file that is
    not there is a mistake. The default path is allowed to be absent: a command line
    that names its provider in full and its Terraform version exactly has said
    everything the manifest would have said, and requiring the file anyway would
    refuse a question the tool can answer.
    """
    if chosen is not None:
        return manifest_reader.load(chosen)
    return manifest_reader.load_optional(DEFAULT_MANIFEST)


def requested_lenses(manifest: Manifest, values: list[str] | None) -> tuple[Lens, ...]:
    """The lens matrix for this run: what was asked for, else what is declared.

    Repeatable and comma separated both work, because a workflow input is one string
    and a person at a terminal repeats the flag.
    """
    if not values:
        if not manifest.lenses:
            raise DocumentError(
                "no Terraform version to read through: nothing is declared here, so "
                "name one with --lens, for example --lens 1.17.2"
            )
        return manifest.lenses

    labels: list[str] = []
    for value in values:
        labels.extend(part.strip() for part in value.split(",") if part.strip())

    lenses: list[Lens] = []
    for label in labels:
        lens = manifest.lens(label)
        if lens not in lenses:
            lenses.append(lens)
    if not lenses:
        raise DocumentError("--lens was given but named no Terraform version")
    return tuple(lenses)


def provider_for(manifest: Manifest, provider: str) -> tuple[ProviderSpec, str]:
    """One provider and the registry it lives in, named either way it can be named.

    A short name is a reference into the manifest, which is the only thing that knows
    what ``azurerm`` stands for. An address names the provider itself and needs
    nothing declared, so ``hashicorp/azurerm`` works with no manifest at all, and a
    private registry is reached by naming its host in front.
    """
    if "/" not in provider:
        return manifest.provider(provider), manifest.defaults.registry_host
    spec, host = manifest_reader.provider_address(provider)
    return spec, host or manifest.defaults.registry_host


def cell_for(manifest: Manifest, provider: str, lens: Lens) -> Cell:
    """The cell naming one provider read through one lens."""
    spec, host = provider_for(manifest, provider)
    return Cell(
        provider=spec,
        lens=lens,
        registry_host=host,
        platform=manifest.defaults.platform,
    )
