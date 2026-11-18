"""The readers that turn a registry reply into the model, and nothing else.

**Registry metadata is not uniformly well formed.** AWS 2.70.3 reports its protocols
as ``["4.0,5.0"]``, one comma-joined string where every other record uses two
entries, and its neighbor 2.70.4 reports the same two protocols correctly as
``["4.0", "5.0"]``. Splitting only on the dot reads the malformed record as protocol
4 alone and silently drops a readable version, so the parser splits on commas too
and a test pins both records.

Separate from the transport in :mod:`tfschema.registry` because a reply is worth
reading in tests that never make a request, and separate from the policy in
:mod:`tfschema.eligibility` because the two refuse for different reasons: a reply
this cannot read is a :class:`tfschema.jsonread.DocumentError`, while a version that
cannot be read here is a well-formed answer the policy then judges.
"""

from __future__ import annotations

from tfschema.eligibility import AvailableVersion
from tfschema.jsonread import DocumentError, read_list, read_mapping, read_sequence, require_mapping
from tfschema.semver import parse_at


def parse_available_versions(document: object, where: str) -> tuple[AvailableVersion, ...]:
    """Read the versions endpoint, tolerating fields this tooling does not use."""
    root = read_mapping(document, where, required={"versions"}, optional={"id", "warnings"})
    entries = read_sequence(root, "versions", where)
    versions = [
        _available_version(entry, f"{where}.versions[{position}]")
        for position, entry in enumerate(entries)
    ]
    return tuple(sorted(versions, key=lambda entry: entry.version))


def _available_version(entry: object, where: str) -> AvailableVersion:
    obj = read_mapping(
        entry,
        where,
        required={"version"},
        # Terraform's registry has carried each of these for years; they are listed so
        # that a genuinely new field is a loud failure rather than a silent omission.
        optional={"protocols", "platforms"},
    )
    text = obj["version"]
    if not isinstance(text, str):
        raise DocumentError(f"{where}.version must be a string, got {text!r}")
    return AvailableVersion(
        version=parse_at(text, f"{where}.version", DocumentError),
        protocols=parse_protocols(obj.get("protocols"), f"{where}.protocols"),
        platforms=parse_platforms(obj.get("platforms"), f"{where}.platforms"),
    )


def parse_protocols(value: object, where: str) -> tuple[int, ...]:
    """Collapse advertised protocol versions to their major numbers.

    Splitting on commas as well as dots is what keeps AWS 2.70.3, whose single entry
    is the string ``"4.0,5.0"``, from being read as protocol 4 alone.
    """
    if value is None:
        return ()
    majors: list[int] = []
    for entry in read_list(value, where):
        if not isinstance(entry, str):
            raise DocumentError(f"{where} must hold strings, got {entry!r}")
        for piece in entry.split(","):
            major = piece.strip().split(".", 1)[0]
            if not major.isdigit():
                raise DocumentError(f"{where} holds {entry!r}, which is not a protocol version")
            majors.append(int(major))
    return tuple(sorted(set(majors)))


def parse_platforms(value: object, where: str) -> frozenset[str]:
    """Render each platform in Terraform's own ``os_arch`` spelling."""
    if value is None:
        return frozenset()
    platforms: set[str] = set()
    for position, entry in enumerate(read_list(value, where)):
        obj = require_mapping(entry, f"{where}[{position}]")
        operating_system, architecture = obj.get("os"), obj.get("arch")
        if not isinstance(operating_system, str) or not isinstance(architecture, str):
            raise DocumentError(f"{where}[{position}] must hold string os and arch, got {obj!r}")
        platforms.add(f"{operating_system}_{architecture}")
    return frozenset(platforms)
