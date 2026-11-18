"""Read and validate ``providers.json``, which declares the defaults.

Validation is deliberately unforgiving. A typo that is merely tolerated becomes a
provider that cannot be addressed or a lens that reads a different Terraform than the
one intended, so unknown keys, malformed versions and contradictory settings all fail
immediately and name the offending location.

The manifest declares the *default* matrix rather than the limit of it: ``--lens``
accepts any Terraform version, and the declared lenses are what a bare invocation
uses. That is what keeps the default reproducible without making the tool refuse
questions it is perfectly able to answer.

It is also optional. A command line that names a provider in full and a Terraform
version exactly has said everything the manifest would have supplied, so
:func:`load_optional` answers with :func:`empty` when there is no file at the default
path. A manifest named explicitly with ``--manifest`` is still required to exist: a
path that was asked for and is not there is a mistake, not a default.

The result is a :class:`tfschema.scope.Manifest`; see that module for the model.

Reading one is pure validation, and nothing here reaches outside the process: the
only imports are JSON, the model, and the one function that names this machine. A
manifest read therefore costs no network client and no subprocess machinery, which is
what keeps it usable from anywhere, tests included.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from tfschema.host import host_platform
from tfschema.jsonread import (
    DocumentError,
    read_int,
    read_list,
    read_mapping,
    read_sequence,
    read_string,
    reject_duplicates,
)
from tfschema.scope import (
    DEFAULT_HOST,
    Defaults,
    Lens,
    Manifest,
    ProviderSpec,
    ScopeError,
)
from tfschema.semver import Version, parse_at


class ManifestError(ScopeError, DocumentError):
    """The manifest is absent, unparseable, or does not describe a usable scope.

    Both at once, deliberately. It is a document that did not validate, which is what
    every other reader in this package raises; and it is a scope that could not be
    resolved, which is what the caller was actually asking for. Inheriting from both
    means neither kind of ``except`` clause stopped seeing it when this type moved
    here from the model.
    """


#: Where the manifest lives, relative to the repository root.
DEFAULT_MANIFEST = Path("providers.json")

#: The schema version of ``providers.json`` itself, declared in the file under the
#: key ``layout_version``. Unrelated to the export tree's layout version in
#: :mod:`tfschema.split`: the two formats change for different reasons, and they
#: merely happen to stand at the same number today.
MANIFEST_VERSION = 1

_SOURCE = re.compile(r"^([0-9A-Za-z][0-9A-Za-z._-]*)/([0-9A-Za-z][0-9A-Za-z._-]*)$")
_HOST = re.compile(r"^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$")
_PLATFORM = re.compile(r"^[a-z0-9]+_[a-z0-9]+$")

#: How many parts a provider address has, with and without a host.
_WITH_HOST = 3
_WITHOUT_HOST = 2


def load(path: Path = DEFAULT_MANIFEST) -> Manifest:
    """Read and validate a manifest from disk."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise ManifestError(f"cannot read the manifest at {path}: {error}") from error
    return loads(text, origin=str(path))


def load_optional(path: Path = DEFAULT_MANIFEST) -> Manifest:
    """The manifest at ``path``, or an empty one when there is no file there.

    For the commands whose arguments can say everything themselves. A file that
    exists but does not validate is still an error: tolerating a broken manifest
    would mean a typo silently changed which provider or which Terraform was read.
    """
    if not path.exists():
        return empty()
    return load(path)


def empty() -> Manifest:
    """A manifest that declares nothing: the public registry and this machine.

    Not a stand-in for a file that should have been there. It is the state of the
    world when nobody has declared anything, so every question has to be asked in
    full on the command line, and the errors from :class:`tfschema.scope.Manifest`
    say so.
    """
    return Manifest(
        layout_version=MANIFEST_VERSION,
        lenses=(),
        defaults=Defaults(registry_host=DEFAULT_HOST, platform=host_platform()),
        providers=(),
    )


def provider_address(text: str) -> tuple[ProviderSpec, str | None]:
    """A provider named in full on the command line, and the lowercased host it named.

    ``hashicorp/azurerm`` is the common form and means the public registry;
    ``registry.terraform.io/hashicorp/azurerm`` names the host as Terraform itself
    reports it, and a private registry is named the same way. A bare ``azurerm`` is
    not an address — it is a short name, which only a manifest can resolve.

    Capitals in a namespace or a name are accepted on purpose, and tightening this to
    lowercase would be wrong. Terraform case-folds a provider source rather than
    refusing it — ``ParseProviderPart`` applies "the usual DNS case mapping and
    normalization rules", so ``HashiCorp/AWS`` is a valid source that resolves to
    ``hashicorp/aws`` — and the public registry answers a mixed-case path directly.
    The registry protocol itself says nothing about case, so rejecting here would
    refuse addresses that genuinely work.
    """
    parts = text.split("/")
    if len(parts) == _WITH_HOST:
        named, namespace, name = parts
        host = named.lower()
        if not _HOST.match(host):
            raise ManifestError(f"{text!r}: {named!r} is not a hostname")
    elif len(parts) == _WITHOUT_HOST:
        host, (namespace, name) = None, parts
    else:
        raise ManifestError(
            f"{text!r} is not a provider address; name it as namespace/name, "
            "for example hashicorp/azurerm"
        )

    source = f"{namespace}/{name}"
    if not _SOURCE.match(source):
        raise ManifestError(
            f"{text!r} is not a provider address: a namespace and a name must each "
            "start with a letter or digit and hold only letters, digits, dots, "
            "underscores and dashes"
        )
    return ProviderSpec(source=source, namespace=namespace, name=name), host


def loads(text: str, origin: str) -> Manifest:
    """Parse and validate a manifest from JSON text."""
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        raise ManifestError(f"{origin} is not valid JSON: {error}") from error
    return from_object(document)


def from_object(document: object) -> Manifest:
    """Validate an already-parsed manifest."""
    try:
        return _manifest(document)
    except ManifestError:
        raise
    except DocumentError as error:
        raise ManifestError(str(error)) from error


def _manifest(document: object) -> Manifest:
    root = read_mapping(
        document, "the manifest", required={"layout_version", "terraform", "defaults", "providers"}
    )

    layout_version = read_int(root, "layout_version", "the manifest")
    if layout_version != MANIFEST_VERSION:
        raise ManifestError(
            f"the manifest declares layout_version {layout_version}, but this tooling "
            f"writes layout_version {MANIFEST_VERSION}"
        )

    return Manifest(
        layout_version=layout_version,
        lenses=_lenses(root["terraform"]),
        defaults=_defaults(root["defaults"]),
        providers=_providers(root["providers"]),
    )


def _defaults(value: object) -> Defaults:
    where = "defaults"
    obj = read_mapping(value, where, required={"registry_host"}, optional={"platform"})

    declared = read_string(obj, "registry_host", where)
    host = declared.lower()
    if not _HOST.match(host):
        raise ManifestError(
            "defaults.registry_host must be a bare hostname, with no scheme, port or "
            f"path, got {declared!r}"
        )

    # Optional, and defaulting to this host. Eligibility is filtered against the
    # platform, so a declared value that disagrees with the machine would refuse
    # every version that is in fact readable here. Declaring it is for the case
    # where that is wanted: asking what is eligible for a platform you are not on.
    platform = host_platform()
    if "platform" in obj:
        platform = read_string(obj, "platform", where)
        if not _PLATFORM.match(platform):
            raise ManifestError(f"defaults.platform must look like 'linux_amd64', got {platform!r}")

    return Defaults(registry_host=host, platform=platform)


def _lenses(value: object) -> tuple[Lens, ...]:
    obj = read_mapping(value, "terraform", required={"lenses"})
    declared = read_sequence(obj, "lenses", "terraform")
    if not declared:
        raise ManifestError("terraform.lenses must declare at least one Terraform version")

    lenses = []
    for position, entry in enumerate(declared):
        where = f"terraform.lenses[{position}]"
        entry_obj = read_mapping(entry, where, required={"version"})
        lenses.append(
            Lens(version=_version(read_string(entry_obj, "version", where), f"{where}.version"))
        )

    reject_duplicates([lens.version for lens in lenses], "terraform.lenses", "Terraform version")
    # Two lenses in one minor series share a label, so output and export paths would
    # collide and a comparison between them could not be named.
    reject_duplicates([lens.label for lens in lenses], "terraform.lenses", "lens label")
    return tuple(lenses)


def _providers(value: object) -> tuple[ProviderSpec, ...]:
    declared = read_list(value, "providers")
    if not declared:
        raise ManifestError("providers must declare at least one provider")

    providers = [
        _provider(entry, f"providers[{position}]") for position, entry in enumerate(declared)
    ]
    # Case-insensitive, because the short name addresses a provider on the command
    # line and becomes a directory name on export.
    reject_duplicates(
        [provider.name.lower() for provider in providers], "providers", "provider name"
    )
    return tuple(providers)


def _provider(value: object, where: str) -> ProviderSpec:
    obj = read_mapping(value, where, required={"source"})

    source = read_string(obj, "source", where)
    match = _SOURCE.match(source)
    if match is None:
        raise ManifestError(f"{where}.source must look like 'namespace/name', got {source!r}")

    return ProviderSpec(source=source, namespace=match.group(1), name=match.group(2))


def _version(text: str, where: str) -> Version:
    return parse_at(text, where, ManifestError)
