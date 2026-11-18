"""Comparing two provider-defined function signatures.

A function has no block and no version, only a signature, and the contract a caller
has with it is the whole of that signature: how many arguments, of what types, and
what comes back. So it is reported as one row carrying the call shape rather than one
row per parameter - the level of detail a caller acts on, with the rest one
``--format patch`` away.

Calls are positional. A parameter's name is therefore documentation rather than
obligation, and renaming one is deliberately not a change; by the same token,
reordering two parameters of the same type is a real break that this schema cannot
express, so no tool reading it can report that.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from tfschema.jsonread import mapping
from tfschema.labels import type_label
from tfschema.rows import Location, Row, row


def compare(
    old: Mapping[str, object], new: Mapping[str, object], location: Location
) -> Iterable[Row]:
    """Every change between two function signatures, excluding deprecation above."""
    before, after = signature(old), signature(new)
    if before != after:
        yield row(location, "", "signature_changed", before=before, after=after)


def signature(schema: object) -> str:
    """One signature as a caller writes the call: ``(string, bool) -> string``.

    A variadic tail is marked ``...``, which is the notation Terraform's own function
    documentation uses rather than one invented here. Public for the same reason
    :func:`tfschema.labels.type_label` is: it is the vocabulary a row is read in.
    """
    function = mapping(schema)
    parameters = function.get("parameters")
    parts = (
        [type_label(mapping(parameter).get("type")) for parameter in parameters]
        if isinstance(parameters, list)
        else []
    )

    variadic = function.get("variadic_parameter")
    if isinstance(variadic, dict):
        parts.append(f"{type_label(variadic.get('type'))}...")

    return f"({', '.join(parts)}) -> {type_label(function.get('return_type'))}"
