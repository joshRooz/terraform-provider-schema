"""Strict, location-reporting readers for untrusted JSON.

Three kinds of JSON arrive from outside this repository: the manifest a maintainer
edits, the schema document Terraform emits, and the metadata the registry returns.
None of them should be read with ``document["key"]``, because the failure then
surfaces as a bare ``KeyError`` or a ``TypeError`` several frames away from the value
that was wrong.

Every reader here names the location it was reading and the value it found, and
rejects unknown keys rather than ignoring them, which is how a renamed field in an
upstream format becomes a loud failure instead of a silently dropped section. A file
holding one of those documents is read here too, for the same reason: "that path is a
directory" and "that file is not JSON" are both answers about foreign content, and
both should name the path.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path

from tfschema.errors import TfschemaError


class DocumentError(TfschemaError, ValueError):
    """A JSON document does not have the shape its reader requires."""


def read_json_file(path: Path, *, error: type[Exception] = DocumentError) -> object:
    """One JSON document from a file, with both failures named by path.

    ``error`` is the type to raise, because the three callers refuse in their own
    currency — a malformed credentials file is a credentials problem — while saying
    the same two things about the same two failures. Passing the class in is what
    lets the wording live in one place without the readers below having to learn
    about every error type above them.
    """
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as cause:
        raise error(f"cannot read {path}: {cause}") from cause
    except json.JSONDecodeError as cause:
        raise error(f"{path} is not valid JSON: {cause}") from cause


def require_mapping(value: object, where: str) -> Mapping[str, object]:
    """Require a JSON object whose keys are data rather than a known schema.

    Schema sections are keyed by resource name, so their keys cannot be checked
    against an expected set the way a manifest's can.
    """
    if not isinstance(value, Mapping):
        raise DocumentError(f"{where} must be an object, got {type(value).__name__}")
    return value


def read_mapping(
    value: object,
    where: str,
    *,
    required: Collection[str],
    optional: Collection[str] = (),
) -> Mapping[str, object]:
    """Require a JSON object, with exactly the keys this schema knows."""
    if not isinstance(value, Mapping):
        raise DocumentError(f"{where} must be an object, got {type(value).__name__}")
    keys = set(value)
    missing = sorted(set(required) - keys)
    if missing:
        raise DocumentError(f"{where} is missing {', '.join(missing)}")
    unknown = sorted(keys - set(required) - set(optional))
    if unknown:
        allowed = ", ".join(sorted(set(required) | set(optional)))
        raise DocumentError(f"{where} has unknown key(s) {', '.join(unknown)}; allowed: {allowed}")
    return value


def read_at(obj: Mapping[str, object], key: str, where: str) -> object:
    """One value under a key, with an absent key reported the way everything else is.

    The readers below are reached after :func:`read_mapping` has checked the keys, so
    an absent one is a programming error rather than a malformed document. It is still
    reported as a located failure: a bare ``KeyError`` from inside a module whose
    whole purpose is to name the location it was reading is the failure this module
    exists to prevent, whoever caused it.
    """
    if key not in obj:
        raise DocumentError(f"{where} is missing {key}")
    return obj[key]


def read_string(obj: Mapping[str, object], key: str, where: str) -> str:
    value = read_at(obj, key, where)
    if not isinstance(value, str) or not value.strip():
        raise DocumentError(f"{where}.{key} must be a non-empty string, got {value!r}")
    return value.strip()


def read_int(obj: Mapping[str, object], key: str, where: str) -> int:
    value = read_at(obj, key, where)
    if not isinstance(value, int) or isinstance(value, bool):
        raise DocumentError(f"{where}.{key} must be an integer, got {value!r}")
    return value


def read_list(value: object, where: str) -> Sequence[object]:
    if not isinstance(value, Sequence) or isinstance(value, str):
        raise DocumentError(f"{where} must be a list, got {type(value).__name__}")
    return value


def read_sequence(obj: Mapping[str, object], key: str, where: str) -> Sequence[object]:
    return read_list(read_at(obj, key, where), f"{where}.{key}")


def mapping(value: object) -> Mapping[str, object]:
    """Read an object leniently: anything that is not one is empty.

    The one reader here that does not refuse what it is given, because a comparison
    asks about two documents at once and absent, empty and the wrong type all mean
    the same thing to it: there is nothing on that side to compare. Refusing instead
    would turn a provider that omits a section into an error rather than a diff.
    """
    return value if isinstance(value, dict) else {}


def reject_duplicates(values: Sequence[object], where: str, noun: str) -> None:
    """Reject a repeated entry in a declared list.

    Declaring the same lens or provider twice is always a mistake, and silently
    de-duplicating it would hide an edit that did not do what its author meant.
    """
    seen: set[object] = set()
    for value in values:
        if value in seen:
            raise DocumentError(f"{where} declares the {noun} {value} twice")
        seen.add(value)
