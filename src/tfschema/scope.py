"""The scope model: lenses, providers, and the cells they cross to form.

These are the objects every other module works with. They are deliberately separate
from the reader that validates ``providers.json``, because the model is what the
registry client, the materializer and the diff command all depend on, and none of
them should have to import JSON validation to learn what a cell is.

A lens is not required to be declared. The manifest names the default matrix, and
``--lens`` accepts any Terraform version, so :class:`Lens` is constructed ad hoc as
readily as it is looked up. Everything derived from a cell is computed here and
nowhere else, so a change of naming is a change in one place.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath

from tfschema.errors import TfschemaError
from tfschema.semver import Version


class ScopeError(TfschemaError, ValueError):
    """A scope cannot be resolved: no such provider, or no such Terraform version.

    The model's own refusal, so that resolving a cell does not depend on the reader
    that validates ``providers.json``. :class:`tfschema.manifest.ManifestError` is a
    kind of this, because a manifest that does not validate is a scope that cannot be
    resolved; the reverse is not true, since a short name can be unresolvable with no
    manifest in sight.
    """


#: Terraform's public registry, which is what a cell is read from unless something
#: says otherwise. Here rather than with the registry client because it is the
#: default of :attr:`Defaults.registry_host`, and a manifest reader needs that
#: default without importing the code that makes network calls.
DEFAULT_HOST = "registry.terraform.io"


@dataclass(frozen=True)
class Lens:
    """One Terraform version, through which a provider's schema is read.

    Schema output is a function of both the provider version and the Terraform
    version, because Terraform serializes the plugin's reply through its own encoder
    and emits only the fields that version knows about. A lens is therefore a content
    axis, not a label: 36% of AWS's surface is invisible to Terraform 1.7.
    """

    version: Version

    @classmethod
    def parse(cls, text: str) -> Lens:
        """A lens from a version on the command line, declared or not."""
        try:
            return cls(Version.parse(text))
        except ValueError as error:
            raise ScopeError(f"{text!r} is not a Terraform version: {error}") from error

    @property
    def label(self) -> str:
        """The short name used in output and paths, ``major.minor``.

        Capabilities land in minor releases, so the minor series explains the content
        of a lens while a routine patch bump leaves it unchanged.
        """
        return self.version.minor_series

    def __str__(self) -> str:
        return str(self.version)


@dataclass(frozen=True)
class Defaults:
    """Settings that apply to every declared provider."""

    registry_host: str
    platform: str


@dataclass(frozen=True)
class ProviderSpec:
    """One provider the manifest names, so it can be addressed by short name."""

    source: str
    namespace: str
    #: The short name, derived from the source rather than declared twice.
    name: str


@dataclass(frozen=True)
class Cell:
    """One provider crossed with one lens: the unit a schema is read through.

    A diff compares two cells. Along the provider axis the lens is held fixed and the
    version moves; across the Terraform axis the version is held fixed and the lens
    moves. Both are the same comparison of two generated documents.
    """

    provider: ProviderSpec
    lens: Lens
    registry_host: str
    platform: str

    @property
    def label(self) -> str:
        """How a cell is named in output: ``aws/1.17``.

        ``label`` because :attr:`Lens.label` is already the word for the short name a
        thing is shown under, and because "scope" names this module and a command
        group besides.
        """
        return f"{self.provider.name}/{self.lens.label}"

    @property
    def provider_address(self) -> str:
        """The fully qualified source address Terraform itself reports."""
        return f"{self.registry_host}/{self.provider.namespace}/{self.provider.name}"

    @property
    def directory(self) -> PurePosixPath:
        """Where an export writes this cell, relative to the output root.

        After the lens segment the path is the literal provider source address, which
        is the most intuitive key for a Terraform audience and extends to other
        namespaces and registries without a redesign.
        """
        return (
            PurePosixPath(self.lens.label)
            / self.registry_host
            / self.provider.namespace
            / self.provider.name
        )

    def with_lens(self, lens: Lens) -> Cell:
        """The same provider read through a different Terraform version."""
        return Cell(
            provider=self.provider,
            lens=lens,
            registry_host=self.registry_host,
            platform=self.platform,
        )


@dataclass(frozen=True)
class Manifest:
    """A validated ``providers.json``: the default lens matrix and the known providers."""

    layout_version: int
    lenses: tuple[Lens, ...]
    defaults: Defaults
    providers: tuple[ProviderSpec, ...]

    @property
    def default_lens(self) -> Lens:
        """The first declared lens, used wherever a lens is optional on the command line."""
        return self.lenses[0]

    def provider(self, name: str) -> ProviderSpec:
        """One declared provider by its short name.

        A short name means nothing without a manifest to resolve it, so when nothing
        is declared the error says how to ask the question instead of listing an
        empty set.
        """
        for provider in self.providers:
            if provider.name == name:
                return provider
        if not self.providers:
            raise ScopeError(
                f"no provider named {name!r}: nothing is declared here, so name it in "
                f"full, for example hashicorp/{name}"
            )
        known = ", ".join(provider.name for provider in self.providers)
        raise ScopeError(f"no provider named {name!r} in the manifest; declared: {known}")

    def lens(self, text: str) -> Lens:
        """A declared lens by label or exact version, else that version read ad hoc.

        An undeclared Terraform version is not an error: the manifest declares the
        default matrix, not the limit of it. Resolving a declared label to its exact
        patch is what keeps the default reproducible.
        """
        for lens in self.lenses:
            if text in (lens.label, str(lens.version)):
                return lens
        if not self.lenses:
            try:
                return Lens.parse(text)
            except ScopeError as error:
                raise ScopeError(
                    f"{error}. Nothing is declared here, so a label like 1.17 has no "
                    "patch to resolve to: name the version in full"
                ) from error
        return Lens.parse(text)
